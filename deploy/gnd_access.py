"""Loopback or socket-activated HTTPS proxy. Administration stays on the host."""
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

STATE=Path('/var/lib/gnd-reader')
PORT=18764
LIFE=90*86400
PROXY_SOCKET='/run/gnd-proxy/reader.sock'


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
<style>body{margin:0;background:#fcfbf8;color:#201f1d;font:16px/1.7 system-ui}main{max-width:430px;margin:14vh auto;padding:24px}
b{font:700 27px Georgia}i{font-style:normal;background:#893c2d;color:white;padding:2px 6px;margin-right:3px}
h1{border-top:1px solid;padding-top:26px;font-size:28px}p{color:#68635e}button,input{box-sizing:border-box;font:inherit;width:100%;padding:11px;border:1px solid #ccc}button{margin-top:16px;color:white;background:#893c2d;cursor:pointer;border:none}</style>
<main><b><i>G</i>ND</b><h1>阅读邀请</h1><p>仅限受邀读者。每个邀请码可使用一次，24 小时内有效。</p>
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
            db.execute('DELETE FROM grants WHERE expires<=?',(now,))
            db.execute('INSERT OR IGNORE INTO people VALUES (?,1)',(name,))
            if not db.execute('SELECT active FROM people WHERE name=?',(name,)).fetchone()[0]:
                raise ValueError('Revoked reader')
            db.execute("DELETE FROM grants WHERE name=? AND kind='invite'",(name,))
            if db.execute("SELECT COUNT(*) FROM grants WHERE name=?",(name,)).fetchone()[0]>=3:
                raise ValueError('Device limit reached')
            db.execute("INSERT INTO grants VALUES (?,?,'invite',?)",(hashcode(code),name,now+86400))
        return code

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
        self.send_header('Referrer-Policy','no-referrer')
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

    def token(self):
        jar=cookies.SimpleCookie()
        try:
            jar.load(self.headers.get('Cookie',''))
            return jar[self.cookie_name].value
        except (KeyError,cookies.CookieError):
            return ''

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
        if path=='/_activation.js':
            return self.send(200,JS,'text/javascript')
        if path=='/_invite' or not self.server.members.allowed(self.token()):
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
                    if action=='invite':
                        result=invite_url(host,members.issue(name))
                    elif action=='revoke':
                        members.revoke(name)
                        result='Revoked'
                    elif action=='list':
                        result=members.report()
                    elif action=='status':
                        result=json.loads((STATE/'current/sync.json').read_bytes())
                    elif action=='test':
                        result=smoke(members,host)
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
