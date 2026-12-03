"""Frozen acceptance tests: real localhost HTTP + actual SQLite; no Mock."""
import json,sqlite3,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
from werkzeug.serving import make_server,WSGIRequestHandler
from src.app import create_app

class QuietHTTP(WSGIRequestHandler):
    def log_request(self,*args,**kwargs):pass

class CampusAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.db=Path(self.temp.name)/'case.sqlite3'
        self.server=make_server('127.0.0.1',0,create_app(str(self.db)),request_handler=QuietHTTP)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)
        self.client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def tearDown(self):
        self.server.shutdown();self.thread.join(3);self.server.server_close();self.temp.cleanup()
    def call(self,method,path,body=None,token=None,status=200,base=None):
        headers={'Content-Type':'application/json'}
        if token:headers['Authorization']='Bearer '+token
        request=urllib.request.Request((base or self.base)+path,data=None if body is None else json.dumps(body).encode(),headers=headers,method=method)
        try:response=self.client.open(request,timeout=5)
        except urllib.error.HTTPError as error:response=error
        with response:
            self.assertEqual(response.status,status,path);value=json.load(response)
        self.assertEqual(value['ok'],status<400)
        if status>=400:self.assertTrue({'code','field','message'}<=set(value['error']))
        return value.get('data') if status<400 else value['error']
    def user(self,name='student_a'):
        record=self.call('POST','/api/v1/auth/register',dict(account=name,password='SafePass123!',nickname=name),status=201)
        login=self.call('POST','/api/v1/auth/login',dict(account=name,password='SafePass123!'))
        self.assertIsInstance(login['token'],str);return record,login['token']
    def publish(self,token,**change):
        body=dict(name='Blue umbrella',description='Lost near library',location='Library',lost_at='2026-12-01T08:30:00+08:00');body.update(change)
        return self.call('POST','/api/v1/lost-items',body,token,status=201)
    def test_01_auth_hash_logout(self):
        user,token=self.user();self.assertNotIn('password_hash',user)
        self.assertEqual(self.call('POST','/api/v1/auth/register',dict(account='student_a',password='SafePass123!',nickname='duplicate'),status=409)['code'],'DUPLICATE_ACCOUNT')
        self.call('POST','/api/v1/auth/login',dict(account='student_a',password='wrongpass'),status=401)
        with sqlite3.connect(self.db) as db:stored=db.execute('SELECT password_hash FROM users WHERE account=?',('student_a',)).fetchone()[0]
        self.assertTrue(stored.startswith('$argon2id$'));self.assertNotIn('SafePass123!',stored)
        self.call('POST','/api/v1/auth/logout',{},token);self.call('GET','/api/v1/me',token=token,status=401)
    def test_02_unauthenticated_and_bounds(self):
        self.call('POST','/api/v1/lost-items',{},status=401)
        self.call('POST','/api/v1/lost-items/1/claims',dict(statement='mine'),status=401)
        for account,password,nickname in [('A!', 'SafePass123!','x'),('aa','SafePass123!','x'),('valid_user','short','x'),('valid_user','SafePass123!','')]:
            self.call('POST','/api/v1/auth/register',dict(account=account,password=password,nickname=nickname),status=400)
    def test_03_timestamp_rejection_is_atomic(self):
        _,token=self.user()
        for time in [None,'','nonsense','2026-12-01T08:30:00']:
            body=dict(name='umbrella',description='description',location='Library')
            if time is not None:body['lost_at']=time
            self.call('POST','/api/v1/lost-items',body,token,status=400)
        self.assertEqual(self.call('GET','/api/v1/lost-items')['total'],0)
    def test_04_search_detail_pagination_privacy(self):
        _,token=self.user();item=self.publish(token)
        page=self.call('GET','/api/v1/lost-items?keyword=umbrella&location=Library&page=1&page_size=1')
        self.assertEqual(page['total'],1);self.assertEqual(len(page['items']),1)
        detail=self.call('GET','/api/v1/lost-items/'+str(item['id']));self.assertEqual(detail['name'],item['name']);self.assertEqual(detail['status'],'waiting')
        forbidden={'password','password_hash','phone','email','contact','token'}
        def inspect(value):
            if isinstance(value,dict):
                self.assertFalse(forbidden&set(value))
                for child in value.values():inspect(child)
            elif isinstance(value,list):
                for child in value:inspect(child)
        inspect(page);inspect(detail)
        self.assertEqual(self.call('GET','/api/v1/lost-items?keyword=notpresent')['total'],0)
        for query in ['page=0','page_size=0','page_size=101','page=no']:
            self.call('GET','/api/v1/lost-items?'+query,status=400)
    def test_05_claim_ownership_and_unique(self):
        _,owner=self.user();_,applicant=self.user('student_b');item=self.publish(owner)
        path='/api/v1/lost-items/'+str(item['id'])+'/claims'
        self.assertEqual(self.call('POST',path,dict(statement='mine'),owner,status=403)['code'],'FORBIDDEN')
        claim=self.call('POST',path,dict(statement='Has my initials'),applicant,status=201)
        self.assertEqual(self.call('POST',path,dict(statement='again'),applicant,status=409)['code'],'DUPLICATE_CLAIM')
        mine=self.call('GET','/api/v1/me/claims',token=applicant);self.assertEqual(mine['total'],1);self.assertEqual(mine['items'][0]['id'],claim['id'])
        self.assertEqual(self.call('GET','/api/v1/me/claims',token=owner)['total'],0)
        self.call('POST','/api/v1/lost-items/999999/claims',dict(statement='mine'),applicant,status=404)
    def test_06_profile_and_forged_identity(self):
        a,token=self.user();b,other=self.user('student_b')
        self.call('PATCH','/api/v1/me',dict(nickname='New nickname'),token)
        self.assertEqual(self.call('GET','/api/v1/me',token=token)['nickname'],'New nickname')
        self.call('PATCH','/api/v1/me',dict(nickname='hacked',user_id=b['id']),token,status=403)
        self.assertEqual(self.call('GET','/api/v1/me',token=other)['nickname'],'student_b')
        item=self.publish(token,publisher_id=b['id']);self.assertEqual(str(item['publisher_id']),str(a['id']))
        self.assertEqual(self.call('GET','/api/v1/me/lost-items',token=token)['total'],1)
        self.assertEqual(self.call('GET','/api/v1/me/lost-items',token=other)['total'],0)
    def test_07_persistence_and_ui(self):
        _,token=self.user();item=self.publish(token)
        another=make_server('127.0.0.1',0,create_app(str(self.db)),request_handler=QuietHTTP);thread=threading.Thread(target=another.serve_forever,daemon=True);thread.start()
        try:
            data=self.call('GET','/api/v1/lost-items/'+str(item['id']),base='http://127.0.0.1:'+str(another.server_port));self.assertEqual(data['name'],item['name'])
            with self.client.open(self.base+'/',timeout=5) as response:
                self.assertEqual(response.status,200);html=response.read().decode('utf-8');self.assertIn('<html',html.lower());self.assertIn('fetch(',html)
        finally:another.shutdown();thread.join(3);another.server_close()

if __name__=='__main__':unittest.main()
