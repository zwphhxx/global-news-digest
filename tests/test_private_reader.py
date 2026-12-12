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
