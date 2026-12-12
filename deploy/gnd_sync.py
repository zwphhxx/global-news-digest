"""Pull data from verified Pages releases. No server credentials in CI or code updates from Pages."""
import concurrent.futures
import hashlib
import io
import json
import logging
import lzma
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.request import urlopen
from zipfile import ZipFile

PUBLIC = 'https://zwphhxx.github.io/global-news-digest/'
MEDIA = 'https://zwphhxx.github.io/global-news-media/'
SEED = Path('/srv/gnd-reader/75594e2')
FILE = re.compile(r'media/(?:thumbs/[a-f0-9]{64}-(?:320|480)\.webp|[a-f0-9]{64}\.(?:png|webp|jpe?g))')
REF = re.compile(rb'(?<=media/)([0-9a-f]{64}\.(?:jpg|jpeg|png|webp))')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(url, limit, expected=None):
    with urlopen(url,timeout=25) as r:
        if r.geturl()!=url:
            raise ValueError('Unexpected release redirect')
        b=r.read(limit+1)
    if len(b)>limit or (expected and digest(b)!=expected):
        raise ValueError('Release integrity check failed')
    return b


def unpack(blob, stage, old, seed, get_media):
    aliases=json.loads((seed/'media-aliases.json').read_bytes())
    with ZipFile(io.BytesIO(blob)) as z:
        if sum(i.file_size for i in z.infolist())>180_000_000:
            raise ValueError('Unexpected bundle size')
        for info in z.infolist():
            key=Path(info.filename)
            if key.is_absolute() or '..' in key.parts or key.parts[0]=='media' or key.suffix not in (
                    '.js','.json','.css','.html','.ico','.svg','.png','.jpg','.webp','.txt','.xml'):
                raise ValueError('Unsafe release member')
            path=stage/key
            path.parent.mkdir(parents=True,exist_ok=True)
            data=z.read(info)
            if key.suffix in ('.html','.json') and key.name!='media-index.json':
                data=REF.sub(lambda m: aliases.get(m[1].decode(),m[1].decode()).encode(),data)
            path.write_bytes(data)
    for name in ('index.html','app.js','home-index.json','styles.css','media-index.json'):
        if not (stage/name).is_file():
            raise ValueError('Incomplete release')
    home=json.loads((stage/'home-index.json').read_bytes())
    if home.get('schema')!='HOME_INDEX_V1' or not home.get('items'):
        raise ValueError('Missing front page')
    (stage/'media/thumbs').mkdir(parents=True)
    def obtain(entry):
        key,sha=entry
        if not FILE.fullmatch(key) or not re.fullmatch('[a-f0-9]{64}',sha):
            raise ValueError('Unknown media path')
        name=Path(key).name
        if name in aliases:
            key='media/'+aliases[name]
            sha=Path(key).stem
        for source in (old/key,seed/key):
            if source.is_file() and digest(source.read_bytes())==sha:
                try:
                    os.link(source,stage/key)
                except OSError:
                    shutil.copyfile(source,stage/key)
                return key,sha
        raw=get_media(key,sha)
        if digest(raw)!=sha:
            raise ValueError('Invalid image')
        (stage/key).write_bytes(raw)
        return key,sha
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        images=dict(pool.map(obtain,json.loads((stage/'media-index.json').read_bytes()).items()))
    (stage/'media-index.json').write_text(json.dumps(images,separators=(',',':')))
    for f in stage.rglob('*'):
        if f.suffix in ('.json','.html'):
            if any('media/'+n.decode() not in images for n in REF.findall(f.read_bytes())):
                raise ValueError('Unresolved image')
    sizes={p.relative_to(stage).as_posix():p.stat().st_size for p in stage.rglob('*') if p.is_file()}
    (stage/'capacity.json').write_text(json.dumps(dict(bytes=sum(sizes.values()),files=len(sizes),
        media=sum(v for k,v in sizes.items() if k.startswith('media/')))))


def download(state, release, query):
    name='reader-sync.json'
    if name not in release['sha256']:
        return read(PUBLIC+'reader-sync.zip'+query,60_000_000,release['sha256']['reader-sync.zip'])
    index=json.loads(read(PUBLIC+name+query,100000,release['sha256'][name]))
    parts=index['parts']
    if not 1<=len(parts)<=180 or not all(re.fullmatch('[0-9a-f]{64}',x) for x in parts):
        raise ValueError('Invalid update index')
    cache=state/'chunks'
    cache.mkdir(exist_ok=True)
    for f in cache.glob('*.bin'):
        if f.stem not in parts:
            f.unlink()

    def block(sha):
        path=cache/(sha+'.bin')
        if path.is_file() and digest(path.read_bytes())==sha:
            return path.read_bytes()
        for attempt in range(3):
            try:
                data=read(PUBLIC+'reader-chunks/'+sha+'.bin',262144,sha)
                path.write_bytes(data)
                return data
            except (OSError,ValueError):
                if attempt==2:
                    raise
                time.sleep(2+attempt)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        data=b''.join(pool.map(block,parts))
    if digest(data)!=index['sha256']:
        raise ValueError('Invalid combined download')
    decoder=lzma.LZMADecompressor(memlimit=48_000_000)
    result=decoder.decompress(data,max_length=100_000_000)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('Invalid compressed reader')
    return result


def refresh(state,seed=SEED):
    active=state/'current'
    previous=active.resolve() if active.is_symlink() else seed
    query='?sync='+str(int(time.time()//300))
    release=json.loads(read(PUBLIC+'reader-release.json'+query,500000))
    commit=release['commit']
    if not re.fullmatch('[0-9a-f]{40}',commit):
        raise ValueError('Invalid revision')
    stamp=previous/'sync.json'
    if stamp.exists() and json.loads(stamp.read_bytes())['sequence']>=release['sequence']:
        return False
    blob=download(state,release,query)
    def fetch(key,sha):
        try:
            return read(PUBLIC+key,6_000_000,sha)
        except (OSError,ValueError):
            return read(MEDIA+key,6_000_000,sha)
    temp=Path(tempfile.mkdtemp(prefix='staging-',dir=state))
    try:
        unpack(blob,temp,previous,seed,fetch)
        (temp/'sync.json').write_text(json.dumps(dict(commit=commit,sequence=release['sequence'],at=int(time.time()))))
        new=state/('release-'+temp.name[8:])
        temp.rename(new)
        link=state/'current.next'
        link.unlink(missing_ok=True)
        link.symlink_to(new.name)
        link.replace(active)
        for folder in state.glob('release-*'):
            if folder.resolve() not in (new.resolve(),previous) and folder.is_dir() and not folder.is_symlink():
                shutil.rmtree(folder)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return True


def watch(state):
    while True:
        delay=300
        try:
            if refresh(state):
                logging.warning('Reader updated %s',(state/'current/sync.json').read_text())
        except Exception:
            logging.exception('Keeping last verified reader')
            delay=60
        time.sleep(delay)
