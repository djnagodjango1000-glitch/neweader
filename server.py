"""Single-account RSS reader. Put it behind HTTPS when serving other devices."""
import argparse
import hashlib
import hmac
import http.client
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element, SubElement, tostring

from defusedxml.common import DefusedXmlException

from feeds import fetch, opml_rows, parse, safe_url

PUBLIC = Path(__file__).with_name('public')
SESSION_SECONDS = 30 * 86400
LOG = logging.getLogger('neweader')
STATIC = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/storage.js': ('storage.js', 'text/javascript; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/sw.js': ('sw.js', 'text/javascript; charset=utf-8'),
    '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
    '/icon-192.png': ('icon-192.png', 'image/png'),
    '/icon-512.png': ('icon-512.png', 'image/png'),
}


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Reader:
    def __init__(self, path):
        self.path = path
        self.refresh_lock = threading.Lock()
        with self.db() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS feeds (
                    id INTEGER PRIMARY KEY, url TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL, etag TEXT NOT NULL DEFAULT '',
                    modified TEXT NOT NULL DEFAULT '', checked TEXT, error TEXT
                );
                CREATE TABLE IF NOT EXISTS placements (
                    feed INTEGER REFERENCES feeds ON DELETE CASCADE,
                    folder TEXT NOT NULL, PRIMARY KEY (feed, folder)
                );
                CREATE TABLE IF NOT EXISTS articles (
                    id TEXT PRIMARY KEY, feed INTEGER REFERENCES feeds ON DELETE CASCADE,
                    title TEXT NOT NULL, url TEXT NOT NULL, body TEXT NOT NULL,
                    published TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0,
                    saved INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS articles_published ON articles(published DESC, id);
                CREATE INDEX IF NOT EXISTS articles_feed ON articles(feed);
                CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, expires INTEGER NOT NULL);
            ''')

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                yield db

    def session(self):
        token = secrets.token_urlsafe(32)
        clock = int(time.time())
        with self.db() as db:
            db.execute('DELETE FROM sessions WHERE expires < ?', (clock,))
            db.execute('INSERT INTO sessions VALUES (?, ?)', (digest(token), clock + SESSION_SECONDS))
        return token

    def authorized(self, token):
        if not token:
            return False
        with self.db() as db:
            return db.execute(
                'SELECT 1 FROM sessions WHERE id=? AND expires>?', (digest(token), int(time.time()))
            ).fetchone() is not None

    def logout(self, token):
        with self.db() as db:
            db.execute('DELETE FROM sessions WHERE id=?', (digest(token),))

    def state(self):
        with self.db() as db:
            db.execute('BEGIN')
            feed_rows = db.execute('SELECT id, url, title, checked, error FROM feeds ORDER BY title, id')
            items = [dict(row) for row in feed_rows]
            folders = {}
            for row in db.execute('SELECT * FROM placements ORDER BY folder'):
                folders.setdefault(row['feed'], []).append(row['folder'])
            for feed in items:
                feed['folders'] = folders.get(feed['id'], [])
            articles = db.execute('''
                SELECT * FROM articles
                WHERE saved=1 OR id IN (SELECT id FROM articles ORDER BY published DESC, id LIMIT 500)
                ORDER BY published DESC, id
            ''')
            return {'feeds': items, 'articles': [dict(row) for row in articles]}

    def store_feeds(self, rows):
        added = 0
        with self.db() as db:
            for row in rows:
                added += db.execute(
                    'INSERT OR IGNORE INTO feeds(url,title) VALUES(?,?)',
                    (row['url'], row['title'] or row['url']),
                ).rowcount
                feed = db.execute('SELECT id FROM feeds WHERE url=?', (row['url'],)).fetchone()['id']
                db.execute('INSERT OR IGNORE INTO placements VALUES (?,?)', (feed, row['folder']))
        return added

    def preview(self, text):
        rows, skipped = opml_rows(text)
        urls = {row['url'] for row in rows}
        with self.db() as db:
            existing = {row['url'] for row in db.execute('SELECT url FROM feeds')}
        return rows, {
            'new': len(urls - existing), 'existing': len(urls & existing),
            'folders': len({row['folder'] for row in rows if row['folder']}), 'skipped': skipped,
        }

    def export(self):
        root = Element('opml', version='2.0')
        SubElement(SubElement(root, 'head'), 'title').text = 'neweader'
        body = SubElement(root, 'body')
        folders = {}
        with self.db() as db:
            rows = db.execute('''
                SELECT f.url, f.title, p.folder FROM feeds f JOIN placements p ON f.id=p.feed
                ORDER BY p.folder, f.title
            ''')
            for row in rows:
                parent = body
                if row['folder']:
                    if row['folder'] not in folders:
                        folders[row['folder']] = SubElement(body, 'outline', text=row['folder'])
                    parent = folders[row['folder']]
                SubElement(parent, 'outline', type='rss', text=row['title'], xmlUrl=row['url'])
        return tostring(root, encoding='utf-8', xml_declaration=True)

    def mutate(self, operations):
        if not isinstance(operations, list) or len(operations) > 100:
            raise ValueError('同期リクエストに問題があります。')
        with self.db() as db:
            for op in operations:
                if (not isinstance(op, dict) or op.get('field') not in ('read', 'saved')
                        or type(op.get('value')) is not bool
                        or any(not isinstance(op.get(key), str) or not 1 <= len(op[key]) <= 100
                               for key in ('id', 'article'))):
                    raise ValueError('同期操作に問題があります。')
                inserted = db.execute('INSERT OR IGNORE INTO operations VALUES (?)', (op['id'],))
                if inserted.rowcount:
                    field = 'read' if op['field'] == 'read' else 'saved'
                    db.execute(f'UPDATE articles SET {field}=? WHERE id=?', (op['value'], op['article']))

    def refresh(self, only=None):
        if not self.refresh_lock.acquire(blocking=False):
            return False
        try:
            with self.db() as db:
                rows = db.execute('SELECT * FROM feeds ORDER BY checked').fetchall()
            for feed in rows:
                if only is not None and feed['url'] != only:
                    continue
                try:
                    self.refresh_feed(feed)
                except (OSError, ValueError, SyntaxError, DefusedXmlException,
                        OverflowError, http.client.HTTPException) as error:
                    message = str(error) if type(error) is ValueError else 'フィードを取得または解析できません。'
                    with self.db() as db:
                        db.execute('UPDATE feeds SET error=?,checked=? WHERE id=?', (message, now(), feed['id']))
            return True
        finally:
            self.refresh_lock.release()

    def refresh_feed(self, feed):
        data, base, etag, modified = fetch(feed['url'], feed['etag'], feed['modified'])
        clock = now()
        if data is None:
            with self.db() as db:
                db.execute('UPDATE feeds SET checked=?,error=NULL WHERE id=?', (clock, feed['id']))
            return
        title, articles = parse(data, base)
        with self.db() as db:
            db.execute('''
                UPDATE feeds SET title=?, etag=?, modified=?, checked=?, error=NULL WHERE id=?
            ''', (title or feed['title'], etag, modified, clock, feed['id']))
            for key, title, link, body, published in reversed(articles):
                article_id = digest(f"{feed['id']}\n{key}")
                db.execute('''
                    INSERT INTO articles(id,feed,title,url,body,published) VALUES(?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET title=excluded.title,url=excluded.url,body=excluded.body
                ''', (article_id, feed['id'], title, link, body, published or clock))


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, mime, headers=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def respond(self, body, status=200, headers=None):
        self.reply(status, json.dumps(body, ensure_ascii=False).encode(), 'application/json; charset=utf-8', headers)

    def token(self):
        try:
            value = SimpleCookie(self.headers.get('Cookie', '')).get('neweader')
            return value.value if value else ''
        except (ValueError, TypeError):
            return ''

    def require_session(self):
        if self.server.reader.authorized(self.token()):
            return True
        self.respond({'error': 'ログインしてください。'}, 401)
        return False

    def cookie(self, token, seconds):
        secure = '; Secure' if self.server.secure_cookie else ''
        return {'Set-Cookie': f'neweader={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={seconds}{secure}'}

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in STATIC:
            filename, mime = STATIC[path]
            self.reply(200, (PUBLIC / filename).read_bytes(), mime)
        elif path in ('/api/state', '/api/export'):
            if not self.require_session():
                return
            if path == '/api/state':
                self.respond(self.server.reader.state())
            else:
                self.reply(200, self.server.reader.export(), 'text/xml; charset=utf-8',
                           {'Content-Disposition': 'attachment; filename="neweader.opml"'})
        else:
            self.respond({'error': 'ページが見つかりません。'}, 404)

    def do_POST(self):
        if self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            self.respond({'error': '別のサイトからの操作は受け付けません。'}, 403)
            return
        path = urlsplit(self.path).path
        if path != '/api/login' and not self.require_session():
            return
        try:
            if self.headers.get_content_type() != 'application/json':
                raise ValueError('JSON データを指定してください。')
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 2 * 1024 * 1024:
                raise ValueError('入力が空か、サイズが上限を超えています。')
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError('入力形式に問題があります。')
            self.post(path, data)
        except (ValueError, SyntaxError, DefusedXmlException) as error:
            message = str(error) if type(error) is ValueError else '入力ファイルを読み込めません。'
            self.respond({'error': message}, 400)

    def post(self, path, data):
        reader = self.server.reader
        if path == '/api/login':
            password = data.get('password')
            if not isinstance(password, str) or not hmac.compare_digest(password.encode(), self.server.password):
                self.respond({'error': 'パスワードが違います。'}, 401)
                return
            self.respond({}, headers=self.cookie(reader.session(), SESSION_SECONDS))
        elif path == '/api/logout':
            reader.logout(self.token())
            self.respond({}, headers=self.cookie('', 0))
        elif path == '/api/sync':
            reader.mutate(data.get('ops'))
            self.respond(reader.state())
        elif path == '/api/subscribe':
            url = safe_url(data.get('url', '').strip()) if isinstance(data.get('url'), str) else ''
            if not url:
                raise ValueError('公開 RSS・Atom の URL を入力してください。')
            folder = data.get('folder', '')
            if not isinstance(folder, str):
                raise ValueError('フォルダ名を入力してください。')
            reader.store_feeds([{'url': url, 'title': '', 'folder': folder.strip()[:240]}])
            threading.Thread(target=reader.refresh, args=(url,), daemon=True).start()
            self.respond(reader.state())
        elif path in ('/api/import/preview', '/api/import'):
            if not isinstance(data.get('opml'), str):
                raise ValueError('OPML ファイルを選んでください。')
            rows, summary = reader.preview(data['opml'])
            if path == '/api/import':
                summary['added'] = reader.store_feeds(rows)
                threading.Thread(target=reader.refresh, daemon=True).start()
            self.respond(summary)
        elif path == '/api/refresh':
            threading.Thread(target=reader.refresh, daemon=True).start()
            self.respond({}, 202)
        else:
            self.respond({'error': '操作が見つかりません。'}, 404)


def refresh_loop(reader, interval):
    while True:
        time.sleep(interval)
        try:
            reader.refresh()
        except Exception:
            LOG.exception('Scheduled feed refresh failed')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', default=3000, type=int)
    parser.add_argument('--db', default='data/neweader.sqlite3', type=Path)
    parser.add_argument('--refresh-minutes', default=15, type=int)
    parser.add_argument('--secure-cookie', action='store_true')
    args = parser.parse_args()
    password = os.environ.get('NEWEADER_PASSWORD', '')
    if len(password) < 16:
        parser.error('NEWEADER_PASSWORD に 16 文字以上のパスワードを設定してください。')
    if args.refresh_minutes < 1:
        parser.error('--refresh-minutes は 1 以上を指定してください。')
    os.umask(0o077)
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.reader = Reader(args.db)
        server.password = password.encode()
        server.secure_cookie = args.secure_cookie
        thread = threading.Thread(target=refresh_loop,
                                  args=(server.reader, args.refresh_minutes * 60), daemon=True)
        thread.start()
        print(f'neweader listening on {args.host}:{args.port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
