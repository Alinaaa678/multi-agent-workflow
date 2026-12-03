import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from werkzeug.serving import make_server

from b04.reference_backend.app import create_app
from b04.reference_backend.auth_profile import AuthProfile
from b04.reference_backend.contracts import utc_now
from b04.reference_backend.repository import SQLiteRepository


def test_found_publication_and_admin_review_over_http(tmp_path):
    repo = SQLiteRepository(tmp_path / 'found.db')
    password = 'example-test-password'
    moderator = AuthProfile(repo, utc_now).register({
        'account': 'moderator', 'password': password, 'nickname': '审核员',
    })
    app = create_app(repository=repo, moderator_ids=[moderator['id']])
    server = make_server('127.0.0.1', 0, app)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f'http://127.0.0.1:{server.server_port}/api/v1'

    def call(method, path, payload=None, token=None):
        headers = {}
        if token:
            headers['Authorization'] = f'Bearer {token}'
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        req = Request(base + path, method=method, headers=headers,
                      data=json.dumps(payload).encode() if payload is not None else None)
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def login(account):
        code, payload = call('POST', '/auth/login', {'account': account, 'password': password})
        assert code == 200
        return payload['data']['token']

    try:
        assert call('POST', '/auth/register', {
            'account': 'publisher', 'password': password, 'nickname': '发布者',
        })[0] == 201
        owner, admin = login('publisher'), login('moderator')
        item = {
            'name': '蓝色雨伞', 'description': '伞柄有银色贴纸', 'location': '图书馆',
            'found_at': '2026-12-03T10:00:00+08:00',
        }
        assert call('POST', '/found-items', item)[0] == 401
        assert call('POST', '/found-items', {**item, 'found_at': 'invalid'}, owner)[1]['error']['field'] == 'found_at'
        code, published = call('POST', '/found-items', item, owner)
        assert code == 201 and published['data']['status'] == 'pending'
        item_id = published['data']['id']
        assert call('GET', '/found-items')[1]['data']['items'] == []
        assert call('GET', '/admin/found-items', token=owner)[0] == 403
        assert call('GET', '/admin/found-items', token=admin)[1]['data']['items'][0]['id'] == item_id

        review = f'/admin/found-items/{item_id}/review'
        allow = {'decision': 'approved', 'reason': '审核通过'}
        assert call('PATCH', review, allow, owner)[0] == 403
        code, approved = call('PATCH', review, allow, admin)
        assert code == 200 and approved['data']['reviewed_at']
        assert call('PATCH', review, allow, admin) == (200, approved)
        assert call('PATCH', review, {'decision': 'rejected', 'reason': '重新审核'}, admin)[0] == 409
        public, = call('GET', '/found-items')[1]['data']['items']
        assert public['id'] == item_id and 'review_reason' not in public and 'publisher_id' not in public

        _, second = call('POST', '/found-items', {**item, 'name': '拒绝样本'}, owner)
        second_id = second['data']['id']
        assert call('PATCH', f'/admin/found-items/{second_id}/review',
                    {'decision': 'rejected', 'reason': '需要补充说明'}, admin)[0] == 200
        assert [row['id'] for row in call('GET', '/found-items')[1]['data']['items']] == [item_id]
        own = {row['id']: row for row in call('GET', '/me/found-items', token=owner)[1]['data']['items']}
        assert own[second_id]['review_reason'] == '需要补充说明'
        with repo.transaction() as tx:
            audited = tx.found(item_id)
            assert audited['reviewer_id'] == moderator['id']
            assert audited['reviewed_at'] == approved['data']['reviewed_at']
    finally:
        server.shutdown()
        worker.join()
        server.server_close()
        repo.close()
