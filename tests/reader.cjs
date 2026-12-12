const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const testEvents = {};
const nav = new Map();
const app = {innerHTML:'',querySelectorAll:()=>[],addEventListener(type,cb){testEvents[type]=cb;},querySelector:()=>null};
const location = {origin:'https://example.org', search:"?view=daily&day=2026-12-07"};
const history = {state:null, pushState(state,unused,url){this.state=state;location.search=url;}, replaceState(){},back(){}};
const document = {getElementById(id){if(id==='app')return app;if(id==='footer-date')return {};if(!nav.has(id)) nav.set(id,{setAttribute(name,value){this[name]=value;},removeAttribute(name){delete this[name];}});return nav.get(id);},addEventListener(type,cb){testEvents[type]=cb;}};
const window = {addEventListener(type, cb){testEvents[type]=cb;},scrollTo(){}};
const mk = (id,level,topic)=>({id,level,topic:{id:topic,label:topic},channel:'时事',title:id+'专用标题',summary:'已核验的进展',why:'影响往后政策',url:'https://source.example/report',source:'原始机构',details:['详细内容']});
const data={editions:[{id:'latest',publishedAt:'2026-12-07T15:58:00Z',stories:[mk('new','B','election'),mk('other','A','markets')]},{id:'earlier',publishedAt:'2026-12-07T07:00:00Z',stories:[mk('old','S','election'),mk('small','C','weather')]},{id:'next-day',publishedAt:'2026-12-07T16:10:00Z',stories:[mk('next','A','next')]}]};
const ctx={app,location,history,document,window,fetch:()=>new Promise(()=>{}),URL,URLSearchParams,Intl,data,FormData:class{get(){return '2026-12-08';}}};
const script=vm.createContext(ctx);
vm.runInContext(fs.readFileSync('frontend/app.js','utf8'),script);
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/2026年12月7日/);
assert.match(app.innerHTML,/new专用标题/);
assert.match(app.innerHTML,/同日相关报道（1）/);
assert.match(app.innerHTML,/old专用标题/);
assert.doesNotMatch(app.innerHTML,/small专用标题|next专用标题/);
assert.match(app.innerHTML,/当日回顾/);
assert.match(app.innerHTML,/view=daily&amp;day=2026-12-07&amp;issue=latest&amp;story=new/);
assert.match(app.innerHTML,/https:\/\/source.example\/report/);
assert.equal(nav.get('nav-feed')['aria-current'],'page');
testEvents.submit({target:{id:'daily-date'},preventDefault(){}});
assert.equal(location.search,'?view=daily&day=2026-12-08');
assert.match(app.innerHTML,/next专用标题/);
assert.doesNotMatch(app.innerHTML,/old专用标题/);
location.search='?view=daily&day=2026-12-07&issue=latest&story=new';
Object.assign(data.editions[0].stories[0], {reported:'2026-12-07', reportedAt:'2026-12-07T01:55:00-05:00'});
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/返回每日重大事件/);
const historical = JSON.parse(fs.readFileSync('content/baseline/news-data.json','utf8')).editions
  .find(edition => edition.stories.some(story => story.id === 'ai-chip-budget'));
ctx.historical = {editions: [historical]};
location.search = `?issue=${historical.id}&story=ai-chip-budget`;
vm.runInContext('startNews(historical)',script);
assert.match(app.innerHTML, /<div class="article-table" role="region"[^>]+>[\s\S]*?<table>[\s\S]*?据报道的进展[\s\S]*?<td>[^<]*至少300亿元/);
location.search='?view=daily&day=2026-12-07&issue=latest&story=new';
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/详细内容/);
assert.match(app.innerHTML,/<time datetime="2026-12-07T06:55:00.000Z">原文 2026-12-07 14:55（北京时间）<\/time>/);
assert.match(app.innerHTML,/<time class="collection-time" datetime="2026-12-07T15:58:00.000Z">本站收录 2026-12-07 23:58（北京时间）<\/time>/);
location.search='?view=archive';
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/view=daily&amp;day=2026-12-07/);
location.search='?r=24h';
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/过去 24 小时要闻/);
assert.match(app.innerHTML,/r=24h&amp;view=all/);
console.log('Daily dates, topic grouping, sources, detail links, and legacy navigation passed.');

const topicIds = Array.from({length: 8}, (_, index) => `topic-${index + 1}`);
ctx.topicArchive = {
  demo: true,
  editions: [
    {id:'current', publishedAt:'2026-12-08T03:00:00Z', stories:[
      ...topicIds.map(id => mk(`current-${id}`, 'A', id)), mk('one-story', 'B', 'standalone')
    ]},
    {id:'previous', publishedAt:'2026-12-08T02:00:00Z', stories:topicIds.map(id => mk(`prior-${id}`, 'B', id))}
  ]
};
vm.runInContext('startNews(topicArchive)', script);
const topicList = app.innerHTML.split('id="topic-list"')[1];
assert.deepEqual([...topicList.matchAll(/href="\?topic=([^"]+)"/g)].map(match => match[1]), topicIds);
assert.match(app.innerHTML,/精选 8 条/);
assert.match(app.innerHTML,/查看全部 17 条新闻/);
assert.doesNotMatch(app.innerHTML,/one-story专用标题|prior-topic-1专用标题/);

location.search='?r=24h&view=all';
vm.runInContext('startNews(topicArchive)', script);
assert.match(app.innerHTML,/<h1>全球新闻<\/h1>/);
assert.doesNotMatch(app.innerHTML,/<h2>全部新闻<\/h2>/);
assert.match(app.innerHTML,/one-story专用标题/);
assert.match(app.innerHTML,/prior-topic-1专用标题/);
assert.match(app.innerHTML,/view=all&amp;r=24h&amp;issue=current&amp;story=current-topic-1/);
location.search='?topic=topic-1';
vm.runInContext('startNews(topicArchive)', script);
assert.match(app.innerHTML,/完整专题时间线/);
assert.ok(app.innerHTML.indexOf('current-topic-1专用标题') < app.innerHTML.indexOf('prior-topic-1专用标题'));
console.log('Importance-based selection, topic tracking, all-news entry and topic timeline passed.');

const coverPhoto = {kind:'editorial-illustration', url:'/media/news.webp', alt:'港口等待出口的乘用车', label:'AI 主题插画 · 汽车出口', credit:'OpenAI ImageGen', license:'本站原创插画', width:1200, height:800};
for (const entry of ctx.topicArchive.editions[0].stories.slice(0, 5)) entry.photo = coverPhoto;
location.search='?r=24h';
vm.runInContext('startNews(topicArchive)', script);
const secondaryHeadlines = app.innerHTML.split('class="featured-list"')[1];
assert.equal([...secondaryHeadlines.matchAll(/<img class="thumb"[^>]*loading="lazy"/g)].length, 4);
assert.doesNotMatch(app.innerHTML, /<figcaption>/);
assert.match(app.innerHTML, /alt="AI 主题插画：港口等待出口的乘用车"/);
location.search='?r=24h&view=all';
vm.runInContext('startNews(topicArchive)',script);
assert.doesNotMatch(app.innerHTML, /<figcaption>/);
assert.equal([...app.innerHTML.matchAll(/class="thumb-frame"/g)].length, 5);

const story = data.editions[0].stories[0];
ctx.addition = {schema:'NEWS_PHOTO_ADDITIONS_V1',photos:[{editionId:'latest',storyId:story.id,photo:coverPhoto}]};
location.search='?view=daily&day=2026-12-07&issue=latest&story=new';
vm.runInContext('applyPhotoAdditions(data, addition); startNews(data)',script);
assert.match(app.innerHTML,/src="https:\/\/example.org\/media\/news.webp"/);
assert.match(app.innerHTML,/width="1200" height="800"/);
assert.match(app.innerHTML, /<figcaption[^>]*><span class="media-kind">AI 插画<\/span>/);
story.photo={...coverPhoto, kind:'reference-photo', label:'资料图', url:'/media/photo.webp'};
vm.runInContext('applyPhotoAdditions(data, addition)',script);
assert.equal(story.photo.url,'/media/photo.webp');
location.search='?view=daily&day=2026-12-07';
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/<img class="thumb" src="https:\/\/example.org\/media\/photo.webp"[^>]+><figcaption[^>]*><span class="media-kind">资料图<\/span>/);
assert.match(app.innerHTML,/<time class="collection-time"[^>]+>收录 12\/07 23:58<\/time>/);
assert.doesNotMatch(app.innerHTML,/<figcaption>/);

const primary = ctx.topicArchive.editions[0].stories[0];
Object.assign(primary, {
  update:'新的程序表决已经完成', status:'等待正式审议', watch:'观察下次会议安排',
  background:'此前规定适用于联邦机构', impactScope:'覆盖拨款到期的相关部门',
  impact:'项目支出拨付可能延后', evidence:'目前仅有程序表决结果',
  sections:[{title:'这次表决的内容', paragraphs:['委员会已经公布新的会议安排与下一轮表决日期。待正式通知。'], sourceUrls:[primary.url, 'https://unlisted.example/other']}],
  sources:[{url:'https://source.example/background',name:'委员会原文'}],
  contextSources:{background:['https://source.example/background']}
});
location.search='?r=24h&view=all&issue=current&story=current-topic-1';
vm.runInContext('startNews(topicArchive)', script);
for (const label of ['本次新增','当前进展','下一个观察节点','事件背景','为什么重要','影响范围','可能影响','已核实与待确认','查看完整专题']) {
  assert.ok(app.innerHTML.includes(label), label);
}
assert.match(app.innerHTML,/href="#source-2"/);
assert.doesNotMatch(app.innerHTML,/article-outline|查看本期简报|>专题 · /);
assert.match(app.innerHTML,/<section class="article-related"><header><h2>同专题此前进展<\/h2><a class="reading-link" href="\?topic=topic-1">查看完整专题 · 2 条进展<\/a><\/header><ol class="article-timeline">/);
assert.equal([...app.innerHTML.matchAll(/href="\?topic=topic-1"/g)].length,1);
assert.match(app.innerHTML,/<strong class="article-lead-sentence">委员会已经公布新的会议安排与下一轮表决日期。<\/strong>待正式通知。/);
assert.match(app.innerHTML,/<section class="article-section article-importance"><h2[^>]+>为什么重要<\/h2>/);
assert.match(app.innerHTML,/<section class="article-section article-evidence"><h2[^>]+>已核实与待确认<\/h2>/);
assert.match(app.innerHTML,/id="source-2" tabindex="-1"><a href="https:\/\/source.example\/background"/);
assert.doesNotMatch(app.innerHTML,/unlisted.example/);
assert.match(app.innerHTML,/返回全部新闻/);
console.log('Article context fields, valid source jumps and return to all news passed.');

location.search='?r=24h&issue=previous&story=prior-topic-1';
vm.runInContext('startNews(topicArchive)', script);
assert.match(app.innerHTML,/<section class="article-related"><header><a class="reading-link" href="\?topic=topic-1">查看完整专题 · 2 条进展<\/a><\/header><\/section>/);
location.search='?r=24h&view=all&issue=current&story=current-topic-1';

primary.sections[0].paragraphs.push('Sx5848 和 XS.5848 与 S.5848 不同。S.5848 仅标一次；机构简称 FERC。<img src=x>');
primary.glossary = [
  {term:'S.5848', definition:'法案编号', url:'https://en.wikipedia.org/wiki/List_of_bills_in_the_119th_United_States_Congress'},
  {term:'联邦能源监管委员会', aliases:['FERC'], definition:'联邦机构', url:'https://en.wikipedia.org/wiki/Federal_Energy_Regulatory_Commission'},
  {term:'非维基来源', definition:'不采用', url:'https://example.org/wiki/entry'},
  {term:'无效来源', definition:'无效', url:'https://user:password@example.org/'},
];
vm.runInContext('startNews(topicArchive)',script);
assert.equal([...app.innerHTML.matchAll(/class="article-term"/g)].length, 2);
assert.match(app.innerHTML, /Sx5848 和 XS\.5848 与 <span class="article-term-wrap"><button[^>]+>S\.5848<\/button>/);
assert.match(app.innerHTML, /<button[^>]+>FERC<\/button><span[^>]+role="group"[^>]+hidden><span[^>]+><strong>联邦能源监管委员会<\/strong><span>联邦机构<\/span><span class="term-actions"><a href="https:\/\/en\.wikipedia\.org\/wiki\/Federal_Energy_Regulatory_Commission"/);
assert.match(app.innerHTML, /class="term-close" type="button">关闭/);
assert.match(app.innerHTML, /。&lt;img src=x&gt;/);
assert.match(app.innerHTML, /<button[^>]+aria-controls="term-bubble-0"/);
assert.match(app.innerHTML, /<dt>联邦能源监管委员会<\/dt>/);
assert.doesNotMatch(app.innerHTML, /非维基来源|无效来源|example\.org\/wiki\/entry|>查看来源<|<img src=x>/);
console.log('Glossary links match whole abbreviations once and preserve escaped article text.');

const titleBeforeTerms = primary.title;
const sectionTitleBeforeTerms = primary.sections[0].title;
primary.title = 'S.5848 的表决';
primary.sections[0].title = 'FERC 与 S.5848';
primary.glossary[1].key = true;
primary.exhibits = [{title:'FERC 预算对照',unit:'S.5848',items:[{label:'FERC',value:100}]}];
vm.runInContext('startNews(topicArchive)',script);
assert.match(app.innerHTML, /<h1[^>]*>S\.5848 的表决<\/h1>/);
assert.match(app.innerHTML, /<h2 id="article-section-1" tabindex="-1">FERC 与 S\.5848<\/h2>/);
assert.match(app.innerHTML, /<h2 id="article-exhibit-1">FERC 预算对照<\/h2>/);
assert.match(app.innerHTML, /<th scope="col">S\.5848<\/th>/);
assert.match(app.innerHTML, /与 <span class="article-term-wrap"><button[^>]+aria-controls="term-bubble-0" aria-describedby="term-bubble-0">S\.5848<\/button>/);
assert.doesNotMatch(app.innerHTML, /显示全部术语|<button[^>]+class="article-term"[^>]+hidden/);
assert.match(app.innerHTML, /<button[^>]+aria-controls="term-bubble-1" aria-describedby="term-bubble-1">FERC<\/button>/);
assert.match(app.innerHTML, /<dt>S\.5848<\/dt><dd>法案编号 <a class="term-source"/);
assert.match(app.innerHTML, /<th scope="row">FERC<\/th><td>100<\/td>/);
assert.equal([...app.innerHTML.matchAll(/aria-controls="term-bubble-0"/g)].length, 1);
primary.title = titleBeforeTerms;
primary.sections[0].title = sectionTitleBeforeTerms;
console.log('Headings stay plain and all body markers are visible alongside the full glossary.');

location.search='?r=24h&view=all&channel=时事&region=北美&level=S';
vm.runInContext('startNews(topicArchive)', script);
const timeLinks = [...app.innerHTML.matchAll(/href="\?(?<query>r=(?:today|yesterday|3d)[^"]+)"/g)];
assert.equal(timeLinks.length, 3);
assert.match(app.innerHTML, /aria-controls="edition-filters" aria-expanded="false"/);
assert.match(app.innerHTML, /id="edition-filters" hidden/);
for (const {groups} of timeLinks) {
  const query = new URLSearchParams(groups.query.replaceAll('&amp;', '&'));
  assert.equal(query.get('channel'),'时事');
  assert.equal(query.get('region'),'北美');
  assert.equal(query.get('level'),'S');
}
assert.match(app.innerHTML,/<option value="北美" selected>/);
console.log('Time links preserve active filters, including selections with no results.');

location.search='?search=1&from=2026-12-08&q=时事';
vm.runInContext('startNews(topicArchive)',script);
assert.match(app.innerHTML, /<span>开始日期<\/span><span class="search-date-control">\s*<input type="date" name="from" value="2026-12-08"/);
assert.match(app.innerHTML, /<span>结束日期<\/span><span class="search-date-control is-empty">\s*<input type="date" name="to" value=""/);
assert.match(app.innerHTML, /<a href="\?search=1">清除筛选<\/a>/);
assert.equal(nav.get('nav-search')['aria-current'], 'page');
location.search='?view=archive';
vm.runInContext('startNews(topicArchive)',script);
assert.equal(nav.get('nav-feed')['aria-current'], 'page');
assert.equal(nav.get('nav-search')['aria-current'], undefined);
console.log('Search date labels, empty state, clear link, and mobile navigation state passed.');

async function testLazyHistory() {
  const [current, previous] = ctx.topicArchive.editions;
  ctx.recent = {demo:true, topicCounts:{'topic-1':2}, editions:[current]};
  let resolveHistory;
  let requests = 0;
  ctx.getHistory = () => {
    requests++;
    return new Promise(resolve => { resolveHistory = resolve; });
  };
  location.search='?r=24h';
  vm.runInContext('startNews(recent, getHistory)', script);
  assert.equal(requests, 0);
  assert.match(app.innerHTML,/查看 2 条专题进展/);
  location.search='?topic=topic-1';
  testEvents.popstate();
  assert.match(app.innerHTML,/正在读取新闻归档/);
  location.search='?r=24h&view=all';
  testEvents.popstate();
  assert.match(app.innerHTML,/<h1>全球新闻<\/h1>/);
  resolveHistory({demo:true, editions:[current, previous]});
  await new Promise(resolve => setImmediate(resolve));
  assert.match(app.innerHTML,/<h1>全球新闻<\/h1>/);
  location.search='?topic=topic-1';
  testEvents.popstate();
  assert.match(app.innerHTML,/prior-topic-1专用标题/);
  assert.equal(requests, 1);
  console.log('The lightweight feed loads history on demand and late responses preserve the current view.');
}
testLazyHistory().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
