import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.kimi_queue import packets, pending_item, focus_leads
from backend.major_kimi import verify, edition, host, CHANNELS

NOW = datetime(2026, 12, 17, 2, 10, tzinfo=timezone.utc)
DAY = NOW.isoformat()
A = 'https://www.nasa.gov/example'
B = 'https://www.bbc.com/example'
LEAD = dict(id='abcdefgh', title='Independent confirmation of an orbital survey', url=B, published=DAY)
QUOTE = 'A complete verbatim sentence is present here.'
SECOND = 'A different article independently describes the same result.'
DRAFT = dict(ok=True, official=1, independent=0, level='A',
    title='虚构演练：轨道观测项目公布初步结果',
    summary='这是虚构集成测试用的中文摘要，用于验证新闻核实和稿件发布门槛的接口是否按设计执行。',
    fact='这是虚构事实段落，两个模拟来源的原文均提供了与同一观测项目相互印证的详细信息。',
    context='这是虚构背景段落，用于展示为什么原件中的项目归属和对照报道必须逐条保持一致。',
    limits='这是虚构限制段落，避免将模拟来源说明和历史数据误当作能够对外发布的真实结论。',
    region='全球', channel=next(iter(CHANNELS.values())), officialQuote=QUOTE, independentQuote=SECOND,
    subject='虚构轨道观测项目', action='公布初步结果', eventDate='2026-12-17',
    topicId='', term='轨道观测')
REVIEW = dict(supported=True, independent=True, novel=True, newFact=True, severity=True)

class TestMajorQueue(TestCase):
    def story(self, draft=None, approval=None, search=None, fetch=None):
        def default_fetch(url):
            return ((QUOTE if url == A else SECOND), DAY)
        with patch('backend.major_kimi.topic_catalog',return_value={}):
            return verify(LEAD,[],NOW,discover=search or (lambda *_:[A]),
                          fetch=fetch or default_fetch,
                          model=lambda fields,*_: (draft if draft is not None else DRAFT)
                          if 'official' in fields else (approval if approval is not None else REVIEW))

    def test_two_origins_and_review(self):
        s=self.story()
        self.assertEqual(s['url'],A)
        self.assertEqual([d['url'] for d in s['sources']],[A,B])
        self.assertEqual(s['eventIdentity']['date'],'2026-12-17')
        self.assertNotIn('glossary',s)
        prior = [dict(windowStart=(NOW-timedelta(hours=1)).isoformat(),
                      windowEnd=(NOW-timedelta(minutes=5)).isoformat(),story_ids=[],stories=[],id="prior")]
        self.assertEqual(edition([s],prior,NOW)['counts']['A'],1)
        with self.assertRaises(ValueError):
            edition([s],[dict(prior[0],windowEnd=(NOW+timedelta(minutes=1)).isoformat())],NOW)

    def test_source_gate(self):
        self.assertIsNone(self.story(search=lambda *_:[]))
        self.assertIsNone(self.story(fetch=lambda _:(QUOTE,DAY)))
        self.assertIsNone(self.story(draft=dict(DRAFT,official=0,independent=1)))
        self.assertIsNone(self.story(draft=dict(DRAFT,officialQuote='Invented quotation that was absent')))
        self.assertIsNone(self.story(draft=dict(DRAFT,summary=DRAFT['summary']+'无依据金额567万元')))
        self.assertIsNone(self.story(draft=dict(DRAFT,eventDate='2026-01-01')))
        self.assertIsNone(self.story(approval=dict(REVIEW,independent=False)))
        self.assertIsNone(self.story(approval=dict(REVIEW,novel=False)))

    def test_urls_and_source_selection(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            return ((QUOTE if url==A else SECOND),DAY)
        self.assertIsNotNone(self.story(search=lambda *_:[
            'http://127.0.0.1/', 'https://www.nasa.gov@127.0.0.1/', 'https://www.nasa.gov:8080/', A],
            fetch=fetch))
        self.assertEqual(seen,[B,A])
        self.assertIsNone(host('https://www.nasa.gov.rewriter.example/'))

    def test_durable_floor_and_test_packets(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'batches').mkdir()
            for ident,test in [('49929061912',False),('49939085773',False),('49940000001',True)]:
                (root/'batches'/f'{ident}.json').write_text(json.dumps(dict(batch=ident,test=test,leads=[])))
            self.assertEqual([k for k,_ in packets(root)],['49939085773'])
        self.assertTrue(pending_item({},NOW))
        self.assertFalse(pending_item({'status':'published'},NOW))
        self.assertFalse(pending_item({'attempts':3},NOW))
        self.assertFalse(pending_item({'nextAt':(NOW+timedelta(seconds=1)).isoformat()},NOW))

    def test_focus_does_not_admit_old_or_unreadable_articles(self):
        cutoff=(NOW-timedelta(minutes=5)).isoformat()
        rows=list(focus_leads({'focus':{'plannedFrom':cutoff,'asOf':DAY}},NOW,
            discover=lambda *_:[A,B,'https://evil.example/'],
            fetch=lambda url:(QUOTE,DAY) if url==A else (SECOND,(NOW-timedelta(hours=8)).isoformat())))
        self.assertEqual({r['url'] for r in rows},{A})

    def test_post_run_counts(self):
        from backend.kimi_queue import summarize
        counts=summarize([{},dict(attempts=1,nextAt=(NOW+timedelta(minutes=1)).isoformat()),
                          dict(attempts=3),dict(status='already_public'),dict(status='published'),
                          dict(storyId='x',attempts=3)],NOW)
        self.assertEqual([counts[k] for k in ('pending','retry','needsReview','unresolved')],[2,1,1,4])

    def test_links_only_discover(self):
        from backend.major_kimi import linked_originals,search
        with patch('backend.major_kimi.source_html',return_value=
                   '<a href="https://www.ftc.gov/news/report">x</a><a href="https://www.ftc.gov@evil.com/a">y</a>'):
            self.assertEqual(linked_originals(B),['https://www.ftc.gov/news/report'])
        data={'output':[dict(type='message',content=[dict(type='output_text',annotations=[
            dict(type='url_citation',url=A),dict(type='url_citation',url='https://evil.com/x')])])]}
        with patch('backend.major_kimi.kimi_response',return_value=data):
            with self.assertRaises(ValueError):
                search({},'major-search')
            data['output'].append(dict(type='web_search_call',status='completed'))
            self.assertEqual(search({},'major-search'),[A])

    def test_budget_and_order(self):
        from backend.kimi_queue import capacity,plan
        with patch('backend.kimi_queue.kimi_call_limit',return_value=10),patch('backend.kimi_queue.KIMI_CALLS') as calls:
            calls.count=8
            self.assertFalse(capacity())
            calls.count=7
            self.assertTrue(capacity())
        with TemporaryDirectory() as tmp:
            packets=[('1',dict(leads=[LEAD])),('2',dict(leads=[dict(LEAD,reviewPriority='S')]))]
            self.assertEqual(plan(packets,Path(tmp),NOW)[0][1],'2')



    def test_vetted_same_batch_pair_bypasses_search_but_not_editorial_review(self):
        from backend.major_kimi import matching_inbox
        vetted = dict(LEAD,url=A,published=(NOW-timedelta(minutes=3)).isoformat())
        stale = dict(vetted,published=(NOW-timedelta(hours=25)).isoformat())
        self.assertEqual(matching_inbox(LEAD,[stale,dict(vetted,url="https://evil.example/")]),[])
        self.assertEqual(matching_inbox(LEAD,[vetted]),[A])
        def fetch(url):
            return ((QUOTE if url==A else SECOND),DAY)
        calls=[]
        def no_search(*_):
            self.fail("Search must not be called after reading a vetted pair")
        def draft(fields,*_):
            calls.append(fields)
            return DRAFT if 'official' in fields else dict(REVIEW,independent=False)
        with patch('backend.major_kimi.topic_catalog',return_value={}):
            self.assertIsNone(verify(LEAD,[],NOW,inbox=[vetted],discover=no_search,fetch=fetch,model=draft))
        self.assertEqual(len(calls),2)

    def test_artifact_only_from_same_repo_main_reading_workflow(self):
        from backend.kimi_queue import reading_candidates
        repo='owner/repo'; batch='49939085773'
        path='.github/workflows/reading-inbox.yml'
        job=dict(id=int(batch),status='completed',head_branch='main',path=path,head_repository={'full_name':repo})
        artifact=dict(name=f'editorial-inbox-{batch}-1',expired=False,size_in_bytes=800)
        row=dict(LEAD)
        def download(*args):
            (Path(args[-1])/'inbox.json').write_text(json.dumps(dict(asOf=DAY,candidates=[row])))
        with patch("backend.kimi_queue.gh_api",side_effect=[job,{'artifacts':[artifact]}]), \
             patch("backend.kimi_queue.run",side_effect=download) as gh:
            self.assertEqual(reading_candidates(batch,DAY,repo),[row])
            self.assertEqual(gh.call_count,1)
        for invalid in [dict(job,head_branch='pr'),dict(job,path='different'),dict(job,head_repository={'full_name':'fork/repo'})]:
            with patch("backend.kimi_queue.gh_api",return_value=invalid), patch("backend.kimi_queue.run") as gh:
                self.assertEqual(reading_candidates(batch,DAY,repo),[])
                gh.assert_not_called()

    def test_history_keeps_review_universe_without_unrelated_summaries(self):
        from backend.major_kimi import bounded_history, duplicate_original
        selected = [
            dict(id=str(i),title="Unrelated regional bulletin",summary="x"*1800,
                 level="A",reportedAt=DAY,url=f'https://www.bbc.com/example/{i}',
                 eventIdentity={'subject':str(i)}) for i in range(99)]
        selected += [dict(selected[0],id="match",title=LEAD["title"])]
        archive = [dict(stories=selected)] + [dict(stories=[])]*61
        archive[-1]["stories"] = [dict(level="B",url=LEAD["url"],sources=[])]
        recent = bounded_history(LEAD,archive)
        self.assertEqual(len(recent),100)
        self.assertEqual([r["id"] for r in recent if "summary" in r],["match"])
        self.assertEqual(recent[-1]["reportedAt"],DAY)
        self.assertTrue(all("eventIdentity" in r for r in recent))
        self.assertTrue(duplicate_original(LEAD,archive))
        self.assertFalse(duplicate_original(dict(LEAD,revised=True),archive))
        with patch("backend.major_kimi.search") as discover:
            self.assertIsNone(verify(LEAD,archive,NOW,discover=discover))
            discover.assert_not_called()

    def test_hold_reason_has_no_content(self):
        from io import StringIO
        from contextlib import redirect_stdout
        log=StringIO()
        with redirect_stdout(log):
            self.assertIsNone(self.story(draft=dict(DRAFT,officialQuote="PRIVATE-RAW-CONTENT utterance that is absent")))
        self.assertEqual(log.getvalue().strip(),"GND_KIMI_MAJOR_HOLD source_roles_independence_or_quote")

    def test_release_index_scope_and_matching(self):
        from backend.major_kimi import release_candidates,release_links
        release_links.cache_clear()
        self.addCleanup(release_links.cache_clear)
        lead=dict(LEAD,title="Unemployment declines in November")
        html="""<a href="/media-centre/media-releases/unemployment-rate">November</a>
        <a href="//evil.test/media-centre/media-releases/unemployment">November</a>
        <a href="/other/unemployment">November</a>
        <a href="/media-centre/media-releases/other">CPI</a>"""
        with patch('backend.major_kimi.source_html',return_value=html) as fetch:
            self.assertEqual(release_candidates(lead),[
                'https://www.abs.gov.au/media-centre/media-releases/unemployment-rate'])
            self.assertEqual(release_candidates(LEAD),[])
            self.assertEqual(release_candidates(dict(lead,url='https://evil.test/article')),[])
            self.assertEqual(fetch.call_count,1)

    def test_exact_quote_references(self):
        self.assertTrue(self.story(draft=dict(DRAFT,officialQuote='Q0',independentQuote='Q0')))
        self.assertIsNone(self.story(draft=dict(DRAFT,officialQuote='Q99')))
        self.assertIsNone(self.story(approval={'supported':True}))
        from backend.major_kimi import passages
        body=' '.join(['Exact text with a long set of words']*16)
        self.assertTrue(all(25<=len(v)<=240 and v in body for v in passages(body)))

    def test_feed_match_time_and_trust(self):
        from backend.major_kimi import ranked_links
        rows=[dict(LEAD,url=A),dict(LEAD,url='https://evil.test/x'),
              dict(LEAD,url='https://www.nasa.gov/old',published=(NOW-timedelta(days=2)).isoformat())]
        self.assertEqual(ranked_links(LEAD,rows),[A])

    def test_independent_feed_to_official_link(self):
        from backend.major_kimi import collect_pair
        other='https://www.theguardian.com/survey'
        def fetch(u):
            return (QUOTE if u==A else SECOND,DAY)
        with patch('backend.major_kimi.read_original',side_effect=fetch),patch(
                'backend.major_kimi.discovery_pool',return_value=[dict(LEAD,url=other)]),patch(
                'backend.major_kimi.linked_originals',side_effect=lambda u:[A] if u==other else []):
            docs,_=collect_pair(LEAD,[B],NOW,{})
            self.assertEqual({d['role'] for d in docs},{'official','independent'})

    def test_no_feed_lookup_when_pair_ready(self):
        from backend.major_kimi import collect_pair
        with patch('backend.major_kimi.discovery_pool') as pool,patch(
                'backend.major_kimi.read_original',return_value=(QUOTE,DAY)):
            collect_pair(LEAD,[A,B],NOW,{})
            pool.assert_not_called()

    def test_focus_partial_failure_keeps_good_region_and_excludes_future(self):
        gaps=[]
        packet={'focus':dict(plannedFrom=(NOW-timedelta(hours=1)).isoformat(),asOf=DAY)}
        def discover(q,task):
            if q['region'].startswith('Asia'):
                raise ValueError('missing')
            return [A,B]
        rows=list(focus_leads(packet,NOW+timedelta(hours=1),missing=gaps,discover=discover,
             fetch=lambda u:(QUOTE, DAY if u==A else (NOW+timedelta(minutes=1)).isoformat())))
        self.assertEqual([r['url'] for r in rows],[A])
        self.assertEqual(len(gaps),2)

    def test_copy_repair_cannot_replace_evidence(self):
        from backend.major_kimi import correct_copy,COPY_KEYS,supported_numbers
        docs=[dict(body='A total of 3.5 million.'),dict(body='The sum was 3.5 million.')]
        self.assertFalse(supported_numbers(['35 million'],docs))
        self.assertTrue(supported_numbers(['3.5 million'],docs))
        copy={key:DRAFT[key] for key in COPY_KEYS}
        self.assertIsNone(correct_copy(DRAFT,docs,lambda *_:dict(copy,official=0)))
        result=correct_copy(DRAFT,docs,lambda *_:dict(copy,summary='3.5 million'))
        self.assertEqual(result['officialQuote'],DRAFT['officialQuote'])
        self.assertEqual(result['eventDate'],DRAFT['eventDate'])

    def test_corrected_copy_still_requires_approval(self):
        from backend.major_kimi import COPY_KEYS,ask
        def fake(payload,secret,task):
            if task=='major-draft':
                return dict(DRAFT,fact=DRAFT['fact']+'567万元')
            if task=='major-copy-repair':
                return {key:DRAFT[key] for key in COPY_KEYS}
            return dict(REVIEW,independent=False)
        with patch('backend.major_kimi.request_text',side_effect=fake) as request,patch(
                'backend.major_kimi.topic_catalog',return_value={}):
            self.assertIsNone(verify(LEAD,[],NOW,discover=lambda *_:[A],
                fetch=lambda u:(QUOTE if u==A else SECOND,DAY),model=ask))
            self.assertEqual([c.args[2] for c in request.call_args_list],
                             ['major-draft','major-copy-repair','major-review'])

    def test_legacy_correction_never_replays_a_dispatch(self):
        from backend.kimi_queue import legacy_copy_retry
        row=dict(LEAD,title='FTC decision')
        state=dict(reason='cross_source_or_editorial_gate',attempts=1,status='held_insufficient_evidence')
        self.assertTrue(legacy_copy_retry(row,state))
        for change in [dict(storyId='x'),dict(dispatchAt=DAY),dict(copyVersion=2),dict(attempts=3)]:
            self.assertFalse(legacy_copy_retry(row,dict(state,**change)))

    def test_unsupported_types_and_values_are_not_logged(self):
        from backend.major_kimi import mismatches,COPY_KEYS
        from contextlib import redirect_stdout
        from io import StringIO
        copy={key:'' for key in COPY_KEYS}
        copy.update(title='11月',summary='7654321美元，4.8%，5.3%')
        log=StringIO()
        with redirect_stdout(log):
            errors=mismatches(copy,[dict(body='November: 4.8%')])
        self.assertEqual([e['category'] for e in errors],['date','money','percent'])
        self.assertNotIn('7654321',log.getvalue())

class TestIndependentNewsrooms(TestCase):
    def run_pair(self,title='Flooding shuts down local roads',domain='www.theguardian.com',
                 shared=False,wire=False,conflict=False,claim='城区道路积水，通行受阻',approval=True):
        from backend.major_kimi import PAIR_DRAFT,PAIR_REVIEW
        other='https://'+domain+'/report'
        left=QUOTE+' '+ ' '.join('river'+str(i) for i in range(90))
        right=SECOND+' '+ ' '.join('town'+str(i) for i in range(90))
        if shared:
            right=SECOND+' '+left
        if wire:
            right='(Reuters) '+right
        copy={k:v for k,v in DRAFT.items() if k in PAIR_DRAFT}
        copy.update(title=claim,firstQuote=QUOTE,secondQuote=SECOND,subject='街道积水',action='通行受阻',
            summary='当地记者在不同街区观察到路面积水，现场车辆已绕行，部分道路通行受阻。')
        def model(fields,*args):
            if fields==PAIR_DRAFT:
                return copy
            self.assertEqual(fields,PAIR_REVIEW)
            self.assertIn('据BBC和',args[1]['draft']['summary'])
            return dict({k:True for k in fields},noConflict=not conflict,separateEvidence=approval)
        with patch('backend.major_kimi.topic_catalog',return_value={}):
            return verify(dict(LEAD,title=title),[],NOW,discover=lambda *_:[other],
                          fetch=lambda url:(left if url==B else right,DAY),model=model)

    def test_observed_incident_discloses_both_outlets(self):
        s=self.run_pair()
        self.assertEqual(s['source'],'BBC')
        self.assertEqual(len(s['sources']),2)
        self.assertIn('据BBC和',s['summary'])
        prior=[dict(windowStart=(NOW-timedelta(hours=1)).isoformat(),
                    windowEnd=(NOW-timedelta(minutes=5)).isoformat(),story_ids=[],stories=[],id='prior')]
        self.assertEqual(edition([s],prior,NOW)['counts']['A'],1)

    def test_rejects_unrelated_or_official_required_topics(self):
        for title in ('Flood policy announced','Bank earnings after flooding',
                      'Flood deaths confirmed','Court ruling on outages','Election disruption',
                      'Google agrees FTC settlement','Quarterly results','Hospital treatment'):
            self.assertIsNone(self.run_pair(title=title))

    def test_rejects_same_newsroom_wires_copies_and_conflicts(self):
        for kwargs in [dict(domain='www.bbc.co.uk'),dict(wire=True),dict(shared=True),
                       dict(conflict=True),dict(approval=False),dict(claim='洪水造成3人受伤'),
                       dict(claim='预计供应中断'),dict(claim='黑客攻击导致供电中断')]:
            self.assertIsNone(self.run_pair(**kwargs))

class RecoveryDesk(TestCase):
    def test_protected_and_nonterminal_routes(self):
        from backend.major_kimi import route
        for title in ('Emergency flood warning','Bank earnings report','Court rules on election'):
            self.assertNotEqual(route(dict(LEAD,title=title),NOW),'source_review')
        self.assertEqual(route(dict(LEAD,reviewPriority='S'),NOW),'priority')
        self.assertEqual(route(dict(LEAD,revised=True),NOW),'priority')
        self.assertEqual(route(dict(LEAD,title='Opinion: a review'),NOW),'opinion_candidate')

    def test_public_reconciliation_preserves_revisions(self):
        from backend.kimi_queue import classify
        rows=[LEAD,dict(LEAD,revised=True)]
        work=[((0,),str(i),dict(leads=[r]),dict(leads={})) for i,r in enumerate(rows)]
        selected,_,_=classify(work,NOW,{LEAD['url']})
        self.assertEqual(set(selected),{('1',LEAD['id'])})
        self.assertEqual(work[0][-1]['leads'][LEAD['id']]['status'],'already_public')

    def test_distinct_upgrades_retained(self):
        from backend.kimi_queue import classify
        rows=[LEAD,LEAD,dict(LEAD,reviewPriority='S')]
        work=[((0,),str(i),dict(leads=[r]),dict(leads={})) for i,r in enumerate(rows)]
        selected,lanes,tiers=classify(work,NOW)
        self.assertEqual(len(selected),2)
        self.assertEqual(lanes['priority'],1)
        self.assertEqual(work[1][-1]['leads'][LEAD['id']]['status'],'repeat_packet')

    def test_attribution_requires_two_passes(self):
        from backend.major_kimi import attributed
        def draft(schema,*_):
            if 'quote' in schema:
                return {k:DRAFT.get(k,QUOTE) for k in schema}
            return {k:True for k in schema}
        with patch('backend.major_kimi.topic_catalog',return_value={}):
            s=attributed(LEAD,[],NOW,fetch=lambda _:(QUOTE,DAY),model=draft)
            self.assertTrue(s['summary'].startswith('据BBC报道'))
            self.assertIsNone(attributed(LEAD,[],NOW,fetch=lambda _:(QUOTE,DAY),
                model=lambda schema,*a:draft(schema,*a) if 'quote' in schema else {}))
            self.assertIsNone(attributed(dict(LEAD,reviewPriority='S'),[],NOW))

    def test_revision_tracks_original(self):
        from backend.major_kimi import track_change
        old=dict(id='old',url=A,title='before',topic={'id':'event'})
        new=dict(old,title='after',summary='new',evidence='confirmed update')
        self.assertIsNone(track_change(dict(new),LEAD,[dict(stories=[old])]))
        revised=track_change(new,dict(LEAD,revised=True),[dict(stories=[old])])
        self.assertEqual(revised['previousStoryId'],'old')
        self.assertNotEqual(revised['id'],'old')
