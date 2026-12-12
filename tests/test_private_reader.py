import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deploy'))
from gnd_access import Members
import gnd_sync as sync


class PrivateReader(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.state=Path(t.name)
        self.members=Members(self.state)

    def test_single_use_expiry_device_cap_revocation(self):
        m=self.members
        nonce=m.issue('one')
        with ThreadPoolExecutor(4) as pool:
            token,=[v for v in pool.map(m.redeem,[nonce]*4) if v]
        self.assertTrue(m.allowed(token))
        self.assertNotIn(token,m.db.read_bytes().decode('latin1'))
        for _ in range(2):
            m.redeem(m.issue('one'))
        with self.assertRaises(ValueError):
            m.issue('one')
        self.assertEqual(m.report(),[('one',1,3,0)])
        m.revoke('one')
        self.assertFalse(m.allowed(token))
        with patch('gnd_access.time.time',return_value=1):
            old=m.issue('another')
        self.assertIsNone(m.redeem(old))

    def test_owner_is_separate_single_use_and_expires(self):
        members = self.members
        invite = members.issue('reader')
        code = members.owner_code()
        self.assertIsNone(members.owner_login(invite))
        self.assertIsNone(members.redeem(code))
        self.assertFalse(members.is_owner(members.redeem(invite)))
        token = members.owner_login(code)
        self.assertIsNone(members.owner_login(code))
        self.assertTrue(members.is_owner(token))
        self.assertFalse(members.allowed(token))
        with patch('gnd_access.time.time', return_value=1):
            expired = members.owner_code()
        self.assertIsNone(members.owner_login(expired))
        with patch('gnd_access.time.time', return_value=10**10):
            self.assertFalse(members.is_owner(token))

    def test_verified_incremental_update_keeps_previous_on_corruption(self):
        seed=self.state/'seed'
        seed.mkdir()
        (seed/'media-aliases.json').write_text('{}')
        b=io.BytesIO()
        with ZipFile(b,'w') as z:
            for key in ('index.html','app.js','styles.css'):
                z.writestr(key,'ok')
            z.writestr('home-index.json',json.dumps({'items':[1],'schema':'HOME_INDEX_V1'}))
            z.writestr('media-index.json',json.dumps({'media/'+sync.digest(b'image')+'.webp':sync.digest(b'image')}))
        release={'commit':'f'*40,'sequence':1,'sha256':{'reader-sync.zip':sync.digest(b.getvalue())}}
        def read(url,*args):
            if 'release.json' in url:
                return json.dumps(release).encode()
            if 'sync.zip' in url:
                return b.getvalue()
            return b'image'
        with patch('gnd_sync.read',side_effect=read) as mock:
            self.assertTrue(sync.refresh(self.state,seed))
            self.assertFalse(sync.refresh(self.state,seed))
            release['sequence']=2
            mock.reset_mock()
            self.assertTrue(sync.refresh(self.state,seed))
            self.assertEqual(mock.call_count,2)
            before=(self.state/'current').resolve()
            release['sequence']=3
            b=io.BytesIO()
            with ZipFile(b,'w') as z:
                z.writestr('../escape','bad')
            with self.assertRaises(ValueError):
                sync.refresh(self.state,seed)
            self.assertFalse((self.state/'escape').exists())
            self.assertEqual(before,(self.state/'current').resolve())

    def test_archive_is_local_retryable_and_reuses_verified_chunks(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
        from reader_bundle import build
        src=self.state/'src'
        src.mkdir()
        (src/'app.js').write_text('const imageRoute = {"base":"external"};')
        (src/'index.html').write_text('home')
        dst=self.state/'reader-sync.json'
        build(src,dst)
        release={'sha256':{'reader-sync.json':sync.digest(dst.read_bytes())}}
        attempts=[]
        def get(url,limit,sha):
            key=url.removeprefix(sync.PUBLIC)
            if key.endswith('.bin'):
                attempts.append(key)
                if len(attempts)==1:
                    raise OSError('network interrupted')
            data=(self.state/key).read_bytes()
            self.assertEqual(sync.digest(data),sha)
            return data
        with patch('gnd_sync.read',side_effect=get),patch('gnd_sync.time.sleep'):
            blob=sync.download(self.state,release,'')
            self.assertEqual(sync.download(self.state,release,''),blob)
            self.assertEqual(len(attempts),2)
        with ZipFile(io.BytesIO(blob)) as z:
            self.assertEqual(z.read('app.js'),b'const imageRoute = null;')

    def test_https_proxy_invitation(self):
        import socket
        import threading
        from http.client import HTTPConnection
        import gnd_access as gate

        domain='news.example.org'
        for bad in ('*','http://example.org','a.example.org:81','example.org/app','a..org','b.example.org\n'):
            with self.assertRaises(ValueError):
                gate.proxy_host(bad)
        with patch.dict('os.environ',{'LISTEN_FDS':''}):
            with self.assertRaises(RuntimeError):
                gate.reader_server(domain)
        address=str(self.state/'web.sock')
        sock=socket.socket(socket.AF_UNIX)
        sock.bind(address)
        sock.listen()
        server=gate.ProxyReader(sock)
        self.addCleanup(server.server_close)
        server.state=self.state
        server.proxy_host=gate.proxy_host(domain)
        server.members=self.members
        t=threading.Thread(target=server.serve_forever,daemon=True)
        t.start()
        self.addCleanup(server.shutdown)
        root=self.state/'current'
        root.mkdir()
        (root/'home-index.json').write_text('{"items":[{"bodyRef":"story.json"}],"leadId":"lead","asOf":"now"}')
        (root/'story.json').write_text('{}')
        (root/'media-index.json').write_text('{"sample.webp":"hash"}')
        (root/'sample.webp').write_bytes(b'test')
        self.assertEqual(gate.smoke(self.members,domain,address),['PASS','lead','now'])
        code=self.members.issue('test')
        self.assertEqual(gate.invite_url(domain,code),'https://news.example.org/_invite#'+code)
        def send(host=domain,proto='https',origin='https://'+domain,cookie='',path='/_join'):
            client=HTTPConnection('localhost',timeout=3)
            client.sock=socket.socket(socket.AF_UNIX)
            client.sock.settimeout(3)
            client.sock.connect(address)
            headers={'Host':host,'Origin':origin,'Content-Type':'application/x-www-form-urlencoded','Cookie':cookie}
            if proto:
                headers['X-Forwarded-Proto']=proto
            client.request('POST',path,'code='+code,headers)
            r=client.getresponse()
            # A no-referrer form emits Origin: null and fails on real browsers.
            self.assertEqual(r.getheader('Referrer-Policy'), 'same-origin')
            r.read()
            client.close()
            return r.status,r.getheader('Set-Cookie')
        for params in (dict(host='localhost:18764'),dict(proto='http'),dict(proto=''),
                       dict(origin='https://other.example.org'),dict(origin='http://'+domain)):
            self.assertEqual(send(**params),(403,None))
        status,cookie=send()
        self.assertEqual(status,303)
        self.assertTrue(cookie.startswith('__Host-gnd='))
        for flag in ('; Secure','; HttpOnly','; Path=/','; SameSite=Lax'):
            self.assertIn(flag,cookie)
        self.assertNotIn('Domain=',cookie)
        session=cookie.split(';')[0]
        self.assertTrue(self.members.allowed(session.split('=')[1]))
        self.assertIn('Max-Age=0',send(cookie=session,path='/_logout')[1])
        self.assertFalse(self.members.allowed(session.split('=')[1]))
