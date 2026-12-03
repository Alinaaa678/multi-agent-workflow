import argparse
import hashlib
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

PREFIX = '/api/v1'
BOUNDS = {'account': (3, 64), 'password': (8, 128), 'nickname': (1, 30),
          'name': (1, 80), 'description': (1, 1000), 'location': (1, 120),
          'statement': (1, 500)}
STATUS = {'REQUIRED_FIELD': 400, 'INVALID_FIELD': 400, 'UNAUTHENTICATED': 401,
          'FORBIDDEN': 403, 'NOT_FOUND': 404, 'DUPLICATE_ACCOUNT': 409,
          'DUPLICATE_CLAIM': 409, 'INVALID_STATE': 409, 'INTERNAL_ERROR': 500}
USER = 'id, account, nickname'
LOST = 'id, publisher_id, name, description, location, lost_at, status'
CLAIM = 'id, lost_item_id, applicant_id, statement, status'
SCHEMA = '''
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, account TEXT NOT NULL UNIQUE,
    nickname TEXT NOT NULL, password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS lost_items (
    id INTEGER PRIMARY KEY, publisher_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL, description TEXT NOT NULL, location TEXT NOT NULL,
    lost_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'waiting' CHECK (status = 'waiting')
);
CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY, lost_item_id INTEGER NOT NULL REFERENCES lost_items(id),
    applicant_id INTEGER NOT NULL REFERENCES users(id), statement TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', UNIQUE(lost_item_id, applicant_id)
);
CREATE INDEX IF NOT EXISTS posts_by_owner ON lost_items(publisher_id, id);
CREATE INDEX IF NOT EXISTS claims_by_applicant ON claims(applicant_id, id);
COMMIT;
'''


class ApiError(Exception):
    def __init__(self, code, field, message):
        super().__init__(message)
        self.code, self.field, self.message = code, field, message


def success(data=None, status=200):
    return jsonify(ok=True, data=data), status


def error(code, field, message, status=None):
    return jsonify(ok=False, error=dict(code=code, field=field, message=message)), status or STATUS[code]


def payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError('INVALID_FIELD', None, 'Send a JSON object.')
    return data


def required(data, key):
    if key not in data:
        raise ApiError('REQUIRED_FIELD', key, 'This field is required.')
    return data[key]


def text_field(data, key):
    value = required(data, key)
    low, high = BOUNDS[key]
    if isinstance(value, str):
        value = value.strip() if key not in ('password', 'account') else value
        if (low <= len(value) <= high and value.strip() and '\x00' not in value
                and not re.search(r'[\ud800-\udfff]', value)
                and (key != 'account' or re.fullmatch(r'[a-z0-9_]+', value))):
            return value
    hint = ' Use lowercase letters, digits or underscores.' if key == 'account' else ''
    raise ApiError('INVALID_FIELD', key, f'Enter {low}–{high} characters.' + hint)


def timestamp(data):
    value = required(data, 'lost_at')
    if isinstance(value, str) and re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])', value):
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return parsed.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
        except (ValueError, OverflowError):
            pass
    raise ApiError('INVALID_FIELD', 'lost_at', 'Enter a valid timestamp with seconds and Z or a numeric offset.')


def page_number(key, default, limit=None):
    raw = request.args.get(key, str(default))
    if re.fullmatch(r'[0-9]{1,19}', raw):
        number = int(raw)
        if number >= 1 and (limit is None or number <= limit):
            return number
    raise ApiError('INVALID_FIELD', key, f'Enter an integer from 1 to {limit}.' if limit else 'Enter a positive page number.')


def create_app(db_path):
    app = Flask(__name__, static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = 32 * 1024
    db_path = str(Path(db_path).resolve())
    passwords = PasswordHasher()
    dummy_hash = passwords.hash(secrets.token_urlsafe(32))

    def connect():
        db = sqlite3.connect(db_path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        return db

    initial = connect()
    try:
        initial.executescript(SCHEMA)
    finally:
        initial.close()

    def database():
        if 'db' not in g:
            g.db = connect()
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop('db', None)
        if db is not None:
            db.close()

    @app.errorhandler(ApiError)
    def handle_api(exc):
        return error(exc.code, exc.field, exc.message)

    @app.errorhandler(HTTPException)
    def handle_http(exc):
        code = {404: 'NOT_FOUND', 405: 'INVALID_FIELD', 413: 'INVALID_FIELD'}.get(exc.code, 'INTERNAL_ERROR')
        return error(code, None, exc.name, exc.code)

    @app.errorhandler(Exception)
    def handle_unexpected(_exc):
        app.logger.error('Unexpected request failure')
        return error('INTERNAL_ERROR', None, 'The request could not be completed.')

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        if request.path.startswith(PREFIX + '/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    def token_hash(token):
        return hashlib.sha256(token.encode('ascii')).hexdigest()

    def identity():
        match = re.fullmatch(r'(?i:Bearer) ([A-Za-z0-9_-]{43})', request.headers.get('Authorization', ''))
        if match:
            digest = token_hash(match[1])
            row = database().execute(
                "SELECT user_id FROM sessions WHERE token_hash=? AND expires_at > unixepoch()", (digest,)
            ).fetchone()
            if row:
                return row['user_id'], digest
        raise ApiError('UNAUTHENTICATED', None, 'Sign in with a valid session.')

    def user_view(db, user_id):
        return dict(db.execute(f'SELECT {USER} FROM users WHERE id=?', (user_id,)).fetchone())

    def lost_view(db, item_id):
        row = None
        if 0 < item_id <= 2**63 - 1:
            row = db.execute(f'SELECT {LOST} FROM lost_items WHERE id=?', (item_id,)).fetchone()
        if row is None:
            raise ApiError('NOT_FOUND', 'id', 'Lost item not found.')
        return dict(row)

    def paged(columns, table, where='', args=()):
        page = page_number('page', 1)
        size = page_number('page_size', 20, 100)
        offset = (page - 1) * size
        db = database()
        with db:
            db.execute('BEGIN')
            total = db.execute(f'SELECT COUNT(*) FROM {table}{where}', args).fetchone()[0]
            rows = [] if offset >= total else db.execute(
                f'SELECT {columns} FROM {table}{where} ORDER BY id DESC LIMIT ? OFFSET ?',
                (*args, size, offset)).fetchall()
        return success(dict(items=[dict(row) for row in rows], total=total, page=page, page_size=size))

    @app.get('/')
    def index():
        return send_from_directory(Path(__file__).resolve().parent, 'index.html')

    @app.post(PREFIX + '/auth/register')
    def register():
        data = payload()
        account, password, nickname = (text_field(data, k) for k in ('account', 'password', 'nickname'))
        encoded = passwords.hash(password)
        db = database()
        with db:
            row = db.execute('INSERT INTO users(account,password_hash,nickname) VALUES (?,?,?) '
                             'ON CONFLICT(account) DO NOTHING RETURNING id', (account, encoded, nickname)).fetchone()
            if row is None:
                raise ApiError('DUPLICATE_ACCOUNT', 'account', 'This account is already registered.')
            result = user_view(db, row['id'])
        return success(result, 201)

    @app.post(PREFIX + '/auth/login')
    def login():
        data = payload()
        account, password = (text_field(data, k) for k in ('account', 'password'))
        db = database()
        row = db.execute('SELECT id,password_hash FROM users WHERE account=?', (account,)).fetchone()
        try:
            passwords.verify(row['password_hash'] if row else dummy_hash,password)
        except VerifyMismatchError:
            row = None
        if row is None:
            raise ApiError('UNAUTHENTICATED', None, 'Incorrect account or password.')
        token = secrets.token_urlsafe(32)
        with db:
            db.execute('DELETE FROM sessions WHERE user_id=? OR expires_at <= unixepoch()', (row['id'],))
            db.execute('INSERT INTO sessions VALUES (?,?,unixepoch()+86400)', (token_hash(token),row['id']))
            result = dict(token=token,user=user_view(db,row['id']))
        return success(result)

    @app.post(PREFIX + '/auth/logout')
    def logout():
        _, digest = identity()
        db = database()
        with db:
            db.execute('DELETE FROM sessions WHERE token_hash=?', (digest,))
        return success()

    @app.get(PREFIX + '/me')
    def get_me():
        user_id, _ = identity()
        if 'user_id' in request.args and request.args['user_id'] != str(user_id):
            raise ApiError('FORBIDDEN', 'user_id', 'You can only access your own profile.')
        return success(user_view(database(), user_id))

    @app.patch(PREFIX + '/me')
    def update_me():
        user_id, _ = identity()
        data = payload()
        if (('user_id' in data and str(data['user_id']) != str(user_id)) or
                ('user_id' in request.args and request.args['user_id'] != str(user_id))):
            raise ApiError('FORBIDDEN', 'user_id', 'You can only update your own profile.')
        nickname = text_field(data, 'nickname')
        db = database()
        with db:
            db.execute('UPDATE users SET nickname=? WHERE id=?', (nickname, user_id))
            result = user_view(db, user_id)
        return success(result)

    @app.get(PREFIX + '/me/lost-items')
    def list_my_posts():
        user_id, _ = identity()
        return paged(LOST, 'lost_items', ' WHERE publisher_id=?', (user_id,))

    @app.get(PREFIX + '/me/claims')
    def list_my_claims():
        user_id, _ = identity()
        return paged(CLAIM, 'claims', ' WHERE applicant_id=?', (user_id,))

    @app.post(PREFIX + '/lost-items')
    def publish_lost():
        user_id, _ = identity()
        data = payload()
        # Ignore client-supplied publisher_id; ownership comes only from the session.
        name, description, location = (text_field(data, k) for k in ('name', 'description', 'location'))
        lost_at = timestamp(data)
        db = database()
        with db:
            cursor = db.execute('INSERT INTO lost_items(publisher_id,name,description,location,lost_at) VALUES (?,?,?,?,?)',
                                (user_id, name, description, location, lost_at))
            result = lost_view(db, cursor.lastrowid)
        return success(result, 201)

    @app.get(PREFIX + '/lost-items')
    def search_lost():
        keyword = request.args.get('keyword', '').strip()
        location = request.args.get('location', '').strip()
        return paged(LOST, 'lost_items',
                     ' WHERE (instr(lower(name),lower(?)) OR instr(lower(description),lower(?)))'
                     ' AND instr(lower(location),lower(?))', (keyword, keyword, location))

    @app.get(PREFIX + '/lost-items/<int:item_id>')
    def get_lost(item_id):
        return success(lost_view(database(), item_id))

    @app.post(PREFIX + '/lost-items/<int:item_id>/claims')
    def create_claim(item_id):
        user_id, _ = identity()
        statement = text_field(payload(), 'statement')
        db = database()
        with db:
            db.execute('BEGIN IMMEDIATE')
            item = lost_view(db, item_id)
            if item['publisher_id'] == user_id:
                raise ApiError('FORBIDDEN', 'id', 'You cannot claim your own item.')
            if item['status'] != 'waiting':
                raise ApiError('INVALID_STATE', 'id', 'This item is not waiting for claims.')
            row = db.execute('INSERT INTO claims(lost_item_id,applicant_id,statement) VALUES (?,?,?) '
                             f'ON CONFLICT(lost_item_id,applicant_id) DO NOTHING RETURNING {CLAIM}',
                             (item_id, user_id, statement)).fetchone()
            if row is None:
                raise ApiError('DUPLICATE_CLAIM', 'id', 'You already applied for this item.')
            result = dict(row)
        return success(result, 201)

    return app


def main():
    parser = argparse.ArgumentParser(description='Campus lost-and-found server')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=5000)
    parser.add_argument('--db', default='campus.sqlite3')
    args = parser.parse_args()
    create_app(args.db).run(host=args.host, port=args.port)


if __name__ == '__main__':
    main()
