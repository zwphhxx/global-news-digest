"""Private reader. Only the host can issue a one-time owner login code."""
from contextlib import closing, contextmanager
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote, parse_qs
import hashlib
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import sqlite3
from socketserver import ThreadingUnixStreamServer
import struct
import sys
import threading
import time

import gnd_sync

mimetypes.add_type('image/webp', '.webp')
mimetypes.add_type('image/x-icon', '.ico')
STATE=Path('/var/lib/gnd-reader')
PORT=18764
LIFE=90*86400
PROXY_SOCKET=os.environ.get('GND_SOCKET_PATH','/run/gnd-proxy/reader.sock')


def proxy_host(host):
    if host and (len(host)>253 or not re.fullmatch(
            r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',host)):
        raise ValueError('Expected a lowercase hostname without scheme, port or path')
    return host


def invite_url(host,code):
    origin='https://'+host if host else f'http://127.0.0.1:{PORT}'
    return origin+'/_invite#'+code


class ProxyReader(ThreadingUnixStreamServer):
    daemon_threads=True

    def __init__(self,listener):
        super().__init__(listener.getsockname(),Gate,bind_and_activate=False)
        self.socket.close()
        self.socket=listener


def reader_server(host):
    if not host and not os.getenv('LISTEN_FDS'):
        return ThreadingHTTPServer(('127.0.0.1',PORT),Gate)
    if not host or os.getenv('LISTEN_FDS')!='1' or os.getenv('LISTEN_PID')!=str(os.getpid()):
        raise RuntimeError('Proxy mode requires one systemd socket and GND_PROXY_HOST')
    listener=socket.socket(fileno=3)
    if (listener.family!=socket.AF_UNIX or listener.getsockname()!=PROXY_SOCKET
            or not listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)):
        raise RuntimeError('Unexpected proxy socket')
    return ProxyReader(listener)


LOGIN="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>阅读邀请 · Global News Digest</title>
<link rel="icon" href="/favicon.ico?v=gnd" sizes="16x16 32x32 48x48" type="image/x-icon">
<style>
body {margin:0;background:#fcfbf8;color:#201f1d;font:16px/1.7 system-ui}
main {max-width:430px;margin:14vh auto;padding:24px}
.brand {
    display:flex;
    align-items:center;
    height:1.24em;
    font:700 clamp(22px,8.2vw,36px)/1 Georgia,"Times New Roman",serif;
    letter-spacing:-.045em;
    white-space:nowrap;
}
.mark {
    display:grid;
    place-items:center;
    height:1.18em;
    padding-inline:.18em;
    margin-right:.13em;
    color:white;
    background:#893c2d;
}
.tail {display:grid;grid-template-columns:0fr;opacity:0}
.tail span {min-width:0;overflow:hidden;padding-block:.1em}
@media (prefers-reduced-motion:no-preference) {
    .tail,.mark {
        animation-duration:1.85s;
        animation-timing-function:cubic-bezier(.65,0,.22,1);
    }
    .tail:not(:last-child) {animation-name:fold,close-words}
    .tail {animation-name:fold}
    .mark {animation-name:seal}
}
@keyframes close-words {
    0%,43% {margin-right:.23em}
    91%,100% {margin-right:0}
}
@keyframes fold {
    0%,43% {grid-template-columns:1fr;opacity:1}
    78% {opacity:0}
    91%,100% {grid-template-columns:0fr;opacity:0}
}
@keyframes seal {
    0%,67% {padding-inline:0;margin-right:0;background:transparent;color:#201f1d}
    100% {padding-inline:.18em;margin-right:.13em;background:#893c2d;color:white}
}
h1 {border-top:1px solid;padding-top:26px;font-size:28px}
p {color:#68635e}
button,input {box-sizing:border-box;font:inherit;width:100%;padding:11px;border:1px solid #ccc}
button {margin-top:16px;color:white;background:#893c2d;cursor:pointer;border:none}
</style>
<main>
<div class="brand" role="img" aria-label="Global News Digest">
    <span class="mark">G</span><span class="tail"><span>lobal</span></span>
    <span>N</span><span class="tail"><span>ews</span></span>
    <span>D</span><span class="tail"><span>igest</span></span>
</div>
<h1>阅读邀请</h1><p>仅限受邀读者。每个邀请码可使用一次，24 小时内有效。</p>
<form method="post" action="/_join"><input required name="code" aria-label="邀请码" placeholder="请输入邀请码" autocomplete="off" maxlength="60"><button>接受邀请并阅读</button></form><p role="status">MESSAGE</p></main>
<script src="/_activation.js"></script></html>"""
JS="""const field=document.querySelector('input');if(location.hash.length>1){field.value=location.hash.slice(1);history.replaceState(null,'','/');field.type='password'}"""
def hashcode(code):
    return hashlib.sha256(code.encode()).hexdigest()


class Members:
    def __init__(self, state):
        self.db=state/'members.sqlite'
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS people(name TEXT PRIMARY KEY, active INTEGER);
            CREATE TABLE IF NOT EXISTS grants(token TEXT PRIMARY KEY, name TEXT, kind TEXT, expires INTEGER);
            CREATE INDEX IF NOT EXISTS byname ON grants(name);
            CREATE TABLE IF NOT EXISTS owner_access(
                token TEXT PRIMARY KEY, kind TEXT NOT NULL, expires INTEGER NOT NULL
            );
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db,timeout=5)) as db, db:
            yield db

    def issue(self,name):
        if not re.fullmatch(r'[\w.-]{1,40}',name):
            raise ValueError('Use a short nickname')
        code=secrets.token_urlsafe(32)
        now=int(time.time())
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM grants WHERE expires<=?',(now,))
            db.execute('INSERT OR IGNORE INTO people VALUES (?,1)',(name,))
            if not db.execute('SELECT active FROM people WHERE name=?',(name,)).fetchone()[0]:
                raise ValueError('Revoked reader')
            db.execute("DELETE FROM grants WHERE name=? AND kind='invite'",(name,))
            if db.execute("SELECT COUNT(*) FROM grants WHERE name=?",(name,)).fetchone()[0]>=3:
                raise ValueError('Device limit reached')
            db.execute("INSERT INTO grants VALUES (?,?,'invite',?)",(hashcode(code),name,now+86400))
        return code

    def owner_code(self):
        code = secrets.token_urlsafe(24)
        with self.connect() as db:
            db.execute("DELETE FROM owner_access WHERE kind='code' OR expires<=?", (time.time(),))
            db.execute("INSERT INTO owner_access VALUES (?, 'code', ?)",
                       (hashcode(code), int(time.time()) + 600))
        return code

    def owner_login(self, code):
        session = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.connect() as db:
            result = db.execute("""UPDATE owner_access SET token=?, kind='session', expires=?
                WHERE kind='code' AND token=? AND expires>?""",
                (hashcode(session), now + 7*86400, hashcode(code), now))
            if result.rowcount:
                return session

    def is_owner(self, session):
        with self.connect() as db:
            return bool(db.execute("""SELECT 1 FROM owner_access WHERE token=?
                AND kind='session' AND expires>?""", (hashcode(session), time.time())).fetchone())

    def redeem(self,code):
        now=int(time.time())
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("""SELECT name FROM grants JOIN people USING(name)
                WHERE token=? AND kind='invite' AND active=1 AND expires>?""",(hashcode(code),now)).fetchone()
            if not row:
                return None
            value=secrets.token_urlsafe(32)
            db.execute("UPDATE grants SET token=?,kind='session',expires=? WHERE token=?",
                       (hashcode(value),now+LIFE,hashcode(code)))
            return value

    def allowed(self,value):
        with self.connect() as db:
            return bool(db.execute("""SELECT 1 FROM grants JOIN people USING(name) WHERE token=?
                AND active=1 AND kind='session' AND expires>?""",(hashcode(value),time.time())).fetchone())

    def revoke(self,name):
        with self.connect() as db:
            db.execute('UPDATE people SET active=0 WHERE name=?',(name,))
            db.execute('DELETE FROM grants WHERE name=?',(name,))

    def report(self):
        with self.connect() as db:
            return db.execute("""SELECT people.name,active,COUNT(CASE WHEN kind='session' THEN 1 END),
                COUNT(CASE WHEN kind='invite' THEN 1 END) FROM people LEFT JOIN grants
                ON people.name=grants.name AND expires>? GROUP BY people.name ORDER BY people.name""",
                (time.time(),)).fetchall()


class Gate(BaseHTTPRequestHandler):
    timeout=12

    @property
    def cookie_name(self):
        return '__Host-gnd' if self.server.proxy_host else 'gnd_local'

    def log_message(self,*args):
        pass

    def end_headers(self):
        self.send_header('X-Robots-Tag','noindex, nofollow, noarchive')
        self.send_header('Cache-Control','private, no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        # Form submissions need a non-null Origin for the same-origin check.
        self.send_header('Referrer-Policy','same-origin')
        self.send_header('Content-Security-Policy',"frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'")
        super().end_headers()

    def send(self,status,body='',mime='text/html',cookie=None):
        data=body.encode()
        self.send_response(status)
        if cookie is not None:
            secure='; Secure' if self.server.proxy_host else ''
            self.send_header('Set-Cookie',f'{self.cookie_name}={cookie}; HttpOnly; SameSite=Lax; Path=/; Max-Age={LIFE if cookie else 0}{secure}')
            self.send_header('Location','/')
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        if data and self.command!='HEAD':
            self.wfile.write(data)

    def host_ok(self):
        hosts=self.headers.get_all('Host',[])
        protocols=self.headers.get_all('X-Forwarded-Proto',[])
        if self.server.proxy_host:
            return hosts==[self.server.proxy_host] and protocols==['https']
        return not protocols and hosts in ([f'127.0.0.1:{PORT}'],[f'localhost:{PORT}'])

    def token(self, name=None):
        jar=cookies.SimpleCookie()
        try:
            jar.load(self.headers.get('Cookie',''))
            return jar[name or self.cookie_name].value
        except (KeyError,cookies.CookieError):
            return ''

    def owner_action(self, payload):
        if not self.server.proxy_host or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
            return self.send(403)
        fields = parse_qs(payload.decode('utf-8', 'replace'))
        action = fields.get('action', [''])[0]
        members = self.server.members
        session = self.token('__Host-gnd-owner')

        def reply(data, status=200, cookie=None):
            body = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            if cookie is not None:
                age = 7*86400 if cookie else 0
                self.send_header('Set-Cookie', f'__Host-gnd-owner={cookie}; Path=/; Secure; '
                                 f'HttpOnly; SameSite=Strict; Max-Age={age}')
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        if action == 'login':
            code = fields.get('code', [''])[0].strip()
            token = members.owner_login(code)
            if not token:
                return reply({'error':'登录码无效或已过期'}, 401)
            return reply({'people': members.report()}, cookie=token)
        if not members.is_owner(session):
            return reply({'error':'请重新登录'}, 401)
        if action == 'logout':
            with members.connect() as db:
                db.execute('DELETE FROM owner_access WHERE token=?', (hashcode(session),))
            return reply({}, cookie='')
        name = fields.get('name', [''])[0].strip()
        result = {}
        if action == 'invite':
            try:
                result['url'] = invite_url(self.server.proxy_host, members.issue(name))
            except ValueError as error:
                messages = {'Device limit reached':'已达三台设备，请先在旧设备退出',
                            'Revoked reader':'此昵称已撤销，请使用新昵称'}
                return reply({'error':messages.get(str(error), '昵称限 1–40 个汉字、字母、数字或 . _ -')}, 400)
        elif action == 'revoke' and name:
            members.revoke(name)
        elif action != 'list':
            return reply({'error':'请求无效'}, 400)
        result['people'] = members.report()
        return reply(result)

    def do_POST(self):
        # Drain a small, bounded form before a rejection or redirect. The client
        # may still be sending the body in a separate write on the Unix socket.
        lengths=self.headers.get_all('Content-Length',[])
        if ('Transfer-Encoding' in self.headers or len(lengths)!=1
                or not re.fullmatch('[0-9]{1,3}',lengths[0])):
            return self.send(400)
        length=int(lengths[0])
        payload=self.rfile.read(length)
        if len(payload)!=length:
            return self.send(400)
        scheme='https://' if self.server.proxy_host else 'http://'
        if not self.host_ok() or self.headers.get_all('Origin',[])!=[scheme+self.headers['Host']]:
            return self.send(403)
        if self.path=='/_admin':
            return self.owner_action(payload)
        if self.path=='/_logout':
            with self.server.members.connect() as db:
                db.execute("DELETE FROM grants WHERE token=? AND kind='session'",(hashcode(self.token()),))
            return self.send(303,cookie='')
        if self.path!='/_join' or self.headers.get_content_type()!='application/x-www-form-urlencoded':
            return self.send(400)
        code=parse_qs(payload.decode('utf-8','replace')).get('code',[''])[0].strip()
        token=self.server.members.redeem(code)
        if token:
            return self.send(303,cookie=token)
        return self.send(403,LOGIN.replace('MESSAGE','邀请码无效、已使用或已过期。'))

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.host_ok():
            return self.send(403)
        path=unquote(urlsplit(self.path).path)
        if path=='/_admin' and self.server.proxy_host:
            return self.send(200, Path(__file__).with_name('friends.html').read_text(encoding='utf-8'))
        if path=='/_activation.js':
            return self.send(200,JS,'text/javascript')
        if path=='/_invite' or (path!='/favicon.ico' and not self.server.members.allowed(self.token())):
            if path in ('/','/index.html','/_invite') or path.endswith('/'):
                return self.send(200,LOGIN.replace('MESSAGE',''))
            return self.send(401)
        if path=='/_logout':
            return self.send(200,'<meta charset=utf-8><form method=post><button>退出阅读</button></form>')
        if '..' in path.split('/') or '\\' in path or '\x00' in path:
            return self.send(404)
        if path.endswith('/'):
            path+='index.html'
        root=(self.server.state/'current').resolve()
        file=(root/path.lstrip('/')).resolve()
        if path=='/favicon.ico' and file != root/'favicon.ico':
            return self.send(404)
        if root not in file.parents or not file.is_file() or file.name=='sync.json':
            return self.send(404)
        with file.open('rb') as stream:
            self.send_response(200)
            self.send_header('Content-Type',mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
            self.send_header('Content-Length',str(os.fstat(stream.fileno()).st_size))
            self.end_headers()
            if self.command!='HEAD':
                shutil.copyfileobj(stream,self.wfile)


def admin(members,host):
    path=STATE/'admin.sock'
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        server.listen(4)
        while True:
            conn,_=server.accept()
            with conn:
                try:
                    if struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=0:
                        continue
                    conn.settimeout(3)
                    action,name=json.loads(conn.recv(1024))
                    if action=='owner-code' and host:
                        result=members.owner_code()
                    elif action=='invite':
                        result=invite_url(host,members.issue(name))
                    elif action=='revoke':
                        members.revoke(name)
                        result='Revoked'
                    elif action=='list':
                        result=members.report()
                    elif action=='status':
                        result=json.loads((STATE/'current/sync.json').read_bytes())
                    elif action=='test':
                        result=smoke(members,host,os.getenv('GND_TEST_SOCKET', PROXY_SOCKET))
                    else:
                        result='Unknown command'
                    conn.sendall(json.dumps(result,ensure_ascii=False).encode())
                except Exception as err:
                    try:
                        conn.sendall(str(err).encode())
                    except OSError:
                        pass


def smoke(members,host='',address=PROXY_SOCKET):
    from http.client import HTTPConnection
    name='test-'+secrets.token_hex(8)
    def request(path,token='',code=''):
        client=HTTPConnection('127.0.0.1',PORT,timeout=5)
        headers={'Origin':f'http://127.0.0.1:{PORT}','Content-Type':'application/x-www-form-urlencoded','Cookie':token}
        if host:
            client.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
            client.sock.settimeout(5)
            client.sock.connect(address)
            headers.update({'Host':host,'Origin':'https://'+host,'X-Forwarded-Proto':'https'})
        client.request('POST' if code else 'GET',path,'code='+code if code else None,headers)
        r=client.getresponse()
        result=r.status,r.getheader('Set-Cookie','').split(';')[0],r.read()
        client.close()
        return result
    try:
        invite=members.issue(name)
        assert request('/home-index.json')[0]==401
        status,token,_=request('/_join',code=invite)
        assert status==303 and token
        assert request('/_join',code=invite)[0]==403
        data=json.loads(request('/home-index.json',token)[2])
        assert request('/'+data['items'][0]['bodyRef'],token)[0]==200
        image=next(iter(json.loads(request('/media-index.json',token)[2])))
        assert request('/'+image)[0]==401 and request('/'+image,token)[0]==200
        members.revoke(name)
        assert request('/home-index.json',token)[0]==401
        return ['PASS',data['leadId'],data['asOf']]
    finally:
        members.revoke(name)
        with members.connect() as db:
            db.execute('DELETE FROM people WHERE name=?',(name,))


if __name__=='__main__':
    if len(sys.argv)>1:
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(STATE/'admin.sock'))
            client.sendall(json.dumps([sys.argv[1],sys.argv[2] if len(sys.argv)>2 else '']).encode())
            print(client.recv(65536).decode())
    else:
        if not (STATE/'current').is_symlink():
            (STATE/'current').symlink_to(gnd_sync.SEED)
        host=proxy_host(os.getenv('GND_PROXY_HOST',''))
        server=reader_server(host)
        server.proxy_host=host
        server.state=STATE
        server.members=Members(STATE)
        threading.Thread(target=admin,args=(server.members,host),daemon=True).start()
        threading.Thread(target=gnd_sync.watch,args=(STATE,),daemon=True).start()
        server.serve_forever()
