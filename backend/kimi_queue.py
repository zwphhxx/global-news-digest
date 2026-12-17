"""Durable Kimi major-news consumer. Queue coordinates and receipts contain no secrets."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import subprocess
from datetime import datetime, timedelta, timezone

from .desk_reconcile import public_bytes
from .desk_model import DiscoveryError, KIMI_CALLS, kimi_call_limit
from .edition_validation import timestamp
from .focus_review import BRANCH
from .major_kimi import INDEXES, discovery_pool, ranked_links, OFFICIAL, MEDIA, edition, verify, search, host, read_original, FAILURES
from .ordinary_desk import publisher_busy, gh_api

RECEIPT_BRANCH = "gnd-kimi-major-receipts"

FLOOR = 49939085773  # first backlog packet after the last known completed ChatGPT pass
TERMINAL = {'published', 'already_public'}


def run(*args, **kw):
    return subprocess.check_output(args, text=True, timeout=25, **kw).strip()


def save(root, name, data):
    path = root / 'kimi-receipts' / f'{name}.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    run('git','-C',str(root),'add',str(path.relative_to(root)))
    if run('git','-C',str(root),'status','--porcelain',str(path.relative_to(root))):
        run('git','-C',str(root),'-c','user.name=github-actions[bot]','-c',
            'user.email=41898282+github-actions[bot]@users.noreply.github.com','commit','-m','Record Kimi major review disposition')
        run('git','-C',str(root),'push','origin',f'HEAD:refs/heads/{RECEIPT_BRANCH}')


def packets(root):
    for path in sorted((root/'batches').glob('*.json'), key=lambda p:(len(p.stem),p.stem)):
        if not path.stem.isdigit() or int(path.stem)<FLOOR:
            continue
        packet = json.loads(path.read_bytes())
        if packet.get('test') is not False or str(packet.get('batch')) != path.stem:
            continue
        yield path.stem, packet


def valid_lead(row):
    try:
        return (isinstance(row['title'],str) and 5 <= len(row['title']) <= 500
                and re.fullmatch(r'[a-zA-Z0-9-]{8,100}',row['id']) and
                timestamp(row['published']) and url_scheme(row['url']))
    except (KeyError,ValueError,TypeError):
        return False


def url_scheme(url):
    return isinstance(url,str) and url.startswith('https://')


def pending_item(row, now):
    if row.get('status') in TERMINAL or row.get('attempts',0)>=3:
        return False
    return not row.get('nextAt') or timestamp(row['nextAt'])<=now


def focus_leads(packet, now, *, discover=search, fetch=read_original, missing=None):
    focus = packet['focus']
    start = timestamp(focus['plannedFrom'])
    end = min(now,timestamp(focus['asOf']))
    seen = set()
    groups = ('Asia Pacific and Chinese-language','Europe and Americas','Africa and Middle East')
    gaps = missing if missing is not None else []
    for group in groups:
        try:
            urls = discover({'region':group,'from':focus['plannedFrom'],'to':focus['asOf'],
                'gaps':focus.get('uncoveredScopes',{}),
                'request':'Search for only genuinely major new events across all desks; original and corroboration. Ignore old events.'},
                'major-focus-search')
        except FAILURES:
            urls = []
        usable = False
        for url in urls[:12]:
            if not host(url) or url in seen:
                continue
            seen.add(url)
            found = fetch(url)
            if not found or not start<=timestamp(found[1])<=end:
                continue
            usable = True
            from hashlib import sha256
            yield dict(id='focus-'+sha256(url.encode()).hexdigest()[:16],url=url,
                       title=found[0][:170],published=found[1],reviewPriority='A')
        if not usable:
            gaps.append(group)
    # Feed pairs are recovery leads, never evidence of completed regional coverage.
    if gaps and discover is search:
        pool = discovery_pool(now)
        known = seen | {row.get('url') for row in packet.get('leads',[])}
        for row in pool:
            if (row['url'] in known or host(row['url']) not in OFFICIAL or
                    not start<=timestamp(row['published'])<=end):
                continue
            if any(host(u) in MEDIA for u in ranked_links(row,pool)):
                from hashlib import sha256
                yield dict(row,id='focus-'+sha256(row['url'].encode()).hexdigest()[:16],
                           reviewPriority='A')


def submit(frozen):
    subprocess.run(['gh','workflow','run','cloud-publish.yml','--ref','main','--json'],
        input=json.dumps(dict(edition_json=json.dumps(frozen,ensure_ascii=False),publish='true')),
        text=True,check=True,timeout=30)


def reading_candidates(batch, lead_time, repo):
    """Read only the exact, completed main-branch Reading-desk inbox artifact."""
    if not isinstance(batch,str) or not re.fullmatch(r"[0-9]{5,20}",batch):
        return []
    try:
        job = gh_api(f"actions/runs/{batch}")
        if (str(job.get("id")) != batch or job.get("status") != "completed"
            or job.get("head_branch") != "main"
            or job.get("path") != ".github/workflows/reading-inbox.yml"
            or job.get("head_repository",{}).get("full_name") != repo):
            return []
        name = f"editorial-inbox-{batch}-1"
        artifacts = gh_api(f"actions/runs/{batch}/artifacts?per_page=40").get("artifacts",[])
        candidates = [row for row in artifacts if row.get("name") == name
                      and row.get("expired") is False
                      and 0 < row.get("size_in_bytes",0) <= 1_000_000]
        if len(candidates) != 1:
            return []
        with TemporaryDirectory() as tmp:
            run("gh","run","download",batch,"--repo",repo,"--name",name,"--dir",tmp)
            file = Path(tmp)/"inbox.json"
            if file.is_symlink() or not file.is_file() or file.stat().st_size > 1_000_000:
                return []
            data = json.loads(file.read_bytes())
        if abs(timestamp(data["asOf"])-timestamp(lead_time)) > timedelta(days=2):
            return []
        rows = data["candidates"]
        return [row for row in rows[:100] if valid_lead(row)]
    except (*FAILURES,subprocess.SubprocessError):
        return []


def failure_code(error):
    if isinstance(error, json.JSONDecodeError):
        return 'invalid_json'
    if isinstance(error,ValueError) and str(error)=='Incomplete Kimi response':
        return 'incomplete_model_response'
    return error.code if isinstance(error, DiscoveryError) else type(error).__name__


def capacity():
    # Reserve one search, one draft and one independent review.
    limit = kimi_call_limit()
    return limit is None or KIMI_CALLS.count + 3 <= limit


def summarize(states, now):
    counts = dict(pending=0, retry=0, needsReview=0, published=0, duplicate=0)
    reasons = {}
    for state in states:
        status = state.get('status')
        if status in TERMINAL:
            key = 'published' if status == 'published' else 'duplicate'
        elif status == 'dispatch_outcome_unknown':
            key = 'needsReview'
        elif state.get('storyId') or pending_item(state, now):
            key = 'pending'
        elif state.get('attempts',0)>=3:
            key = 'needsReview'
        else:
            key = 'retry'
        counts[key] += 1
        if status not in TERMINAL:
            reason = state.get('reason') or status or 'not_attempted'
            reasons[reason] = reasons.get(reason,0)+1
    return dict(counts, unresolved=sum(counts[k] for k in ('pending','retry','needsReview')),
                reasons=reasons)


def legacy_copy_retry(row,state):
    # One early retry for index-backed drafts held before exact copy checks.
    # This consumes an existing attempt, never resetting the lifetime limit.
    return (state.get('reason')=='cross_source_or_editorial_gate'
            and state.get('status')=='held_insufficient_evidence'
            and state.get('attempts')==1 and not state.get('storyId')
            and not state.get('dispatchAt') and not state.get('copyVersion')
            and any(re.search(rule[0],row.get('title',''),re.I) for rule in INDEXES))


def plan(backlog, root, now):
    work = []
    for batch, packet in backlog:
        path = root/'kimi-receipts'/f'{batch}.json'
        receipt = json.loads(path.read_bytes()) if path.exists() else dict(batch=batch,leads={},focus={})
        def priority(row):
            state = receipt['leads'].get(row.get('id'),{})
            due = not state.get('storyId') and (pending_item(state,now) or legacy_copy_retry(row,state))
            return (not due, row.get('reviewPriority')!='S', not legacy_copy_retry(row,state),state.get('attempts',0))
        packet['leads'] = sorted(packet.get('leads',[]),key=priority)
        focus = receipt['focus']
        sweep = packet.get('focus') and focus.get('status')!='searched_sources_only' and pending_item(focus,now)
        rank = (-1,) if sweep else min((priority(r) for r in packet['leads']),default=(2,))
        work.append((rank,batch,packet,receipt))
    return sorted(work,key=lambda entry:entry[0])


def main():
    assert os.environ.get('GND_DESK_PROVIDER')=='kimi' and os.environ.get('GND_KIMI_REGION')=='cn'
    now = datetime.now(timezone.utc)
    if not os.environ.get('GND_KIMI_API_KEY'):
        raise ValueError('Production Kimi credential not available')
    root = Path(os.environ.get('RUNNER_TEMP','/tmp'))/'major-kimi-queue'
    run('gh','auth','setup-git')
    run('git','fetch','--depth=1','origin',BRANCH)
    queue = root.with_name('major-kimi-inputs')
    run('git','worktree','add','--detach',str(queue),'FETCH_HEAD')
    if run('git','ls-remote','--heads','origin',RECEIPT_BRANCH):
        run('git','fetch','--depth=1','origin',RECEIPT_BRANCH)
    run('git','worktree','add','--detach',str(root),'FETCH_HEAD')
    archive = sorted((json.loads(p.read_bytes()) for p in Path('content/editions').glob('issue-*.json')),
                     key=lambda q:q['windowEnd'],reverse=True)
    backlog = list(packets(queue))
    if not backlog:
        print('GND_KIMI_QUEUE '+json.dumps(dict(packets=0,attempted=0,status='idle')))
        return
    archive_lookup = {t['id']:e for e in archive for t in e['stories']}
    try:
        public = {t['id']:e for e in json.loads(public_bytes('news-data.json'))['editions'] for t in e['stories']}
    except FAILURES:
        public = {}
    took=0
    busy = publisher_busy()
    stats=dict(packets=len(backlog),attempted=0,supported=0,published=0,newPublished=0,
               duplicate=0,pending=0,retry=0,needsReview=0,invalid=0,focusSearchesFinished=0)
    inbox_cache = {}
    states = []
    dispatched = False
    for _,batch,packet,receipt in plan(backlog,root,now):
        leads = receipt['leads']
        focus = receipt['focus']
        before = json.dumps(receipt,sort_keys=True)
        if packet.get('focus') and took < 1 and focus.get('status') != 'searched_sources_only' and pending_item(focus,now):
            focus['attempts'] = focus.get('attempts',0)+1
            try:
                gaps = []
                retained = {r['id']:r for r in focus.get('leads',[])}
                for item in focus_leads(packet,now,missing=gaps):
                    retained.setdefault(item['id'],item)
                focus['leads'] = list(retained.values())[:12]
                focus['missingRegions'] = gaps
                if gaps:
                    focus.update(status='retry',reason='partial_region_sources',
                                 nextAt=(now+timedelta(minutes=35)).isoformat())
                else:
                    focus['status'] = 'searched_sources_only'
                    focus.pop('reason',None)
                    stats['focusSearchesFinished']+=1
                focus['slots'] = packet['focus']['slots']
            except FAILURES as error:
                focus.update(status='retry', reason=failure_code(error),nextAt=(now+timedelta(minutes=35)).isoformat())
            took+=1
        rows = {r['id']:r for r in [*packet.get('leads',[]),*focus.get('leads',[])] if valid_lead(r)}
        for row in sorted(rows.values(),key=lambda r:r.get('reviewPriority')!='S'):
            row.setdefault('reviewPriority','unrated')
            state = leads.setdefault(row['id'],{})
            states.append(state)
            iid = state.get('storyId')
            if iid and iid in public and iid in archive_lookup and public[iid] == archive_lookup[iid]:
                stats['newPublished']+=int(state.get('status')!='published')
                state.update(status='published', issue=public[iid]['id'],
                             delaySeconds=max(0,int((timestamp(public[iid]['publishedAt'])-timestamp(row['published'])).total_seconds())))
                continue
            if iid and iid in archive_lookup:
                state['status']='awaiting_public_readback'
                continue
            if iid and iid in public:
                state['status']='awaiting_archive_confirmation'
                continue
            if iid:
                # Dispatch may have been accepted even if the client timed out
                # or the worker died. Never submit a second edition on absence
                # alone; an operator can reconcile against the publisher runs.
                if state.get('dispatchAt') and now-timestamp(state['dispatchAt']) >= timedelta(minutes=40):
                    state.update(status='dispatch_outcome_unknown',reason='publisher_receipt_required')
                continue
            if not pending_item(state,now) and not legacy_copy_retry(row,state):
                continue
            if took>=6 or busy or dispatched or not capacity():
                continue
            # Never approve a headline-only match or use a pending publisher edition as evidence.
            if any(row['url'] in [s['url'], *(a['url'] for a in s.get('sources',[]))]
                    for e in archive if e['story_ids'] and e['stories'][0]['id'] in public
                    and e == public[e['stories'][0]['id']] for s in e['stories'] if s['level'] in 'SA'):
                if not row.get('revised'):
                    state.update(status='already_public', source=row['url'])
                    continue
            took+=1
            stats['attempted']+=1
            state['attempts']=state.get('attempts',0)+1
            state['nextAt']=(now+timedelta(minutes=30*state['attempts'])).isoformat()
            try:
                if batch not in inbox_cache:
                    inbox_cache[batch]=reading_candidates(batch,row['published'],os.environ['GITHUB_REPOSITORY'])
                reasons=[]
                state['copyVersion']=2
                story=verify(dict(row,_attempt=state['attempts'],_prior=state.get('reason')),archive,now,
                             inbox=[*inbox_cache[batch],*rows.values()],reasons=reasons)
                if not story:
                    state.update(status='held_insufficient_evidence',reason=reasons[-1] if reasons else 'cross_source_or_editorial_gate')
                    continue
                state.pop('reason',None)
                stats['supported']+=1
                if publisher_busy() or {p['path'] for p in gh_api('git/trees/main:content/editions')['tree']
                                           if p['path'].startswith('issue-')} != {e['id']+'.json' for e in archive}:
                    state.update(status='retry',reason='archive_advanced')
                    continue
                frozen=edition([story],archive,datetime.now(timezone.utc))
                # Save pending identity before dispatch; a crash cannot claim success or lose the batch.
                state.update(status='dispatch_pending',storyId=story['id'],issue=frozen['id'], dispatchAt=now.isoformat())
                save(root,batch,receipt)
                submit(frozen)
                state['status']='awaiting_public_readback'
                dispatched=True  # reserve one publication per invocation
            except (*FAILURES,subprocess.SubprocessError) as error:
                state.update(status='retry',reason=failure_code(error))
        stats['invalid']+=len(packet.get('leads',[]))-sum(bool(valid_lead(r)) for r in packet.get('leads',[]))
        if json.dumps(receipt,sort_keys=True)!=before:
            receipt['checkedAt']=now.isoformat()
            save(root,batch,receipt)
    stats.update(summarize(states,now))
    stats.update(modelCalls=KIMI_CALLS.count, publisherBusy=bool(busy))
    stats['verificationRate'] = stats['supported']/stats['attempted'] if stats['attempted'] else None
    report = Path('gnd-kimi-major-queue.json')
    report.write_text(json.dumps(stats,indent=2)+'\n')
    print('GND_KIMI_QUEUE '+json.dumps(stats),flush=True)


if __name__ == '__main__':
    main()
