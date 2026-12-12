'use strict';
const $ = s => document.querySelector(s);
const {stories, features} = JSON.parse($('#edition').textContent);
const byId = new Map(stories.map(x => [x.contentId, x]));
const sorted = [...stories].sort((a,b) => Date.parse(b.windowEnd) - Date.parse(a.windowEnd));
const labels = {home:'首页',news:'全球新闻',voice:'全球声音',company:'全球公司',events:'事件追踪',saved:'收藏',search:'搜索'};
const formats = {trend:'地区热搜',discussion:'社区讨论',statement:'公开发言'};
const esc = s => String(s ?? '').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const safe = url => /^https?:\/\//i.test(url) ? esc(url) : '#';
const symbols = {
 search:'<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>',
 saved:'<path d="M5 3h14v18l-7-5-7 5z"/>',
 moon:'<path d="M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1"/>',
 arrow:'<path d="M3 12h17m-6-6 6 6-6 6"/>',
 back:'<path d="M21 12H4m6-6-6 6 6 6"/>',
 filter:'<path d="M3 7h6m4 0h8M3 17h10m4 0h4"/><circle cx="11" cy="7" r="2"/><circle cx="15" cy="17" r="2"/>'
};
const icon = name => `<svg aria-hidden="true" viewBox="0 0 24 24">${symbols[name]}</svg>`;
const key = 'gnd-preview-v2';
let state = {saved:[],seen:[],size:1,dark:matchMedia('(prefers-color-scheme: dark)').matches};
try { Object.assign(state, JSON.parse(localStorage.getItem(key))); } catch {}
let timer;
function toast(message) {
  $('#toast').textContent = message;
  clearTimeout(timer);
  timer = setTimeout(() => $('#toast').textContent = '',2200);
}
function persist() {
  try { localStorage.setItem(key,JSON.stringify(state)); }
  catch { toast('浏览器限制保存，本次阅读期间有效'); }
}
function appearance() {
  document.documentElement.classList.toggle('dark',state.dark);
  document.documentElement.style.setProperty('--reading',[16,18,21][state.size]+'px');
  $('.tools').innerHTML = `<button data-action="theme" aria-label="切换至${state.dark?'浅':'深'}色">${icon(state.dark?'sun':'moon')}</button>
    <a href="#saved">${icon('saved')}收藏</a><a href="#search">${icon('search')}搜索</a>`;
}
function clock(value) {
  return new Date(Date.parse(value)+28800000).toISOString().slice(0,16).replace('T',' ');
}
const time = x => clock(x.windowEnd).slice(5).replace('-','/');
const peers = x => x.eventId ? sorted.filter(y=>y.eventId===x.eventId && y!==x) : [];
const events = features.map(id=>byId.get(id)).filter(x=>peers(x).length);
const article = x => '#article/'+encodeURIComponent(x.contentId);
const eventURL = x => '#event/'+encodeURIComponent(x.eventId);
function link(x) {
  return `<a class="${state.seen.includes(x.contentId)?'seen':''}" href="${article(x)}">${esc(x.title)}</a>`;
}
function image(x,wide=false) {
  const m=x.media;
  if (!m) return '';
  const type = m.kind==='editorial-illustration'?'AI 插画':'资料图';
  return `<a class="photo" href="${article(x)}" tabindex="-1" aria-label="${esc(x.title)}">
    <img ${wide?'fetchpriority="high"':'loading="lazy"'} alt="${esc(m.alt)}" src="${m.url}"><span>${type}</span></a>`;
}
document.addEventListener('error',e=>{if(e.target.matches?.('.photo img')) e.target.parentElement.remove()},true);
function saveButton(x) {
  const saved=state.saved.includes(x.contentId);
  return `<button data-action="save" data-id="${esc(x.contentId)}" aria-pressed="${saved}" aria-label="${saved?'移出收藏':'收藏文章'}">${icon('saved')}</button>`;
}
const rubric = x => formats[x.format] || labels[x.kind];
function meta(x) {
  return `<div class="meta"><b>${rubric(x)}</b><span>${esc(x.kind==='news'?x.channel:x.sources[0].label)}</span><time>${time(x)}</time></div>`;
}
function more(x) {
  return peers(x).length ? `<a class="follow" href="${eventURL(x)}">事件追踪 · ${peers(x).length+1} 篇${icon('arrow')}</a>` : '';
}
function row(x) {
  return `<article class="row">${image(x)}<div>${meta(x)}<h2>${link(x)}</h2><p>${esc(x.summary)}</p>${more(x)}</div>${saveButton(x)}</article>`;
}
function tile(x) {
  return `<article class="tile">${image(x)}${meta(x)}<h2>${link(x)}</h2><p>${esc(x.summary)}</p>${more(x)}</article>`;
}
function home() {
  const [lead,...picks]=features.map(id=>byId.get(id));
  const latest=sorted.filter(x=>!features.includes(x.contentId)&&!peers(x).length).slice(0,4);
  return `<div class="dateline"><span>2026 年 12 月 12 日　星期六</span><span>北京 ${time(sorted[0]).slice(-5)}　·　精选样刊</span></div>
  <div class="front"><article class="lead">
    ${image(lead,true)}
    <div class="leadmeta"><b>头条</b>　${esc(lead.channel)}　·　${esc(lead.sources[0].label)} ${saveButton(lead)}</div>
    <h1>${link(lead)}</h1><p>${esc(lead.summary)}</p>
    <div class="links"><a href="${article(lead)}">阅读全文 ${icon('arrow')}</a>${more(lead)}</div>
  </article>
  <aside><div class="section"><h2>最新动态</h2><a href="#news">全球新闻 ${icon('arrow')}</a></div>
    ${latest.map(x=>`<article class="short"><div><div class="meta"><b>${time(x).slice(-5)}</b>${rubric(x)}</div><h3>${link(x)}</h3></div>${image(x)}</article>`).join('')}
  </aside></div>
  <div class="section"><h2>编辑精选</h2><a href="#events">事件追踪 ${icon('arrow')}</a></div>
  <div class="grid">${picks.map(tile).join('')}</div>`;
}
function chart(x) {
  if(!x.chart) return '';
  const max=Math.max(...x.chart.values.map(v=>v[1]));
  return `<figure><strong>${esc(x.chart.label)}</strong>${x.chart.values.map(([period,v])=>
    `<div class="bar"><span>${esc(period)}</span><b>${v.toLocaleString('zh-CN',{minimumFractionDigits:2})}</b>
    <i style="width:${v/max*100}%"></i></div>`).join('')}<figcaption>来源 · ${source(x.sources[0])}</figcaption></figure>`;
}
const source = s => `<a target="_blank" rel="noopener noreferrer" href="${safe(s.url)}">${esc(s.label)} ↗</a>`;
const back = `<button data-action="back">${icon('back')}返回</button>`;
function tracking(x) {
  const group=[x,...peers(x)].sort((a,b)=>Date.parse(a.windowEnd)-Date.parse(b.windowEnd));
  return `<div class="reading">${back}<div class="eyebrow">事件追踪</div><h1>${esc(x.title)}</h1><p>${esc(x.summary)}</p>
  ${chart(x)}<h2>报道时间线</h2><small>按本站收录窗口排列 · 北京时间</small>
  <div class="timeline">${group.map(y=>`<article><div class="meta"><b>${labels[y.kind]}</b>${time(y)}</div><h3>${link(y)}</h3><p>${esc(y.summary)}</p>${source(y.sources[0])}</article>`).join('')}</div></div>`;
}
function annotate(terms) {
  const walker = document.createTreeWalker($('.prose'), NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  terms.forEach((term,index)=>{
    const text = nodes.find(n=>n.data.includes(term.term));
    if (!text || !term.term) return;
    const word = text.splitText(text.data.indexOf(term.term));
    const tail = word.splitText(term.term.length);
    nodes.splice(nodes.indexOf(text)+1,0,tail);
    const button = document.createElement('button');
    button.className='term';
    button.textContent=term.term;
    button.onclick=()=>{
      const dialog=$('dialog');
      dialog.querySelector('h2').textContent=$('main').querySelectorAll('details summary')[index].textContent;
      dialog.querySelector('p').textContent=term.definition;
      dialog.showModal();
    };
    word.replaceWith(button);
  });
}
let definitions=[];
function detail(x) {
  const profile=[...x.companies,...peers(x).flatMap(y=>y.companies)];
  const terms=[...profile,...x.glossary];
  const unique=terms.filter((v,i)=>terms.findIndex(t=>t.term===v.term)===i);
  definitions=unique;
  const m=x.media;
  const paragraphs=x.sections.map(s=>`${s.title?`<h2>${esc(s.title)}</h2>`:''}
    ${s.paragraphs.filter(p=>p!==x.summary).map(p=>`<p>${esc(p)}</p>`).join('')}`).join('');
  return `<div class="reading"><div class="toolbar">${back}<button data-action="size" aria-label="调整正文字号">Aa</button>${saveButton(x)}</div>
    <div class="eyebrow">${rubric(x)}　·　${esc(x.sources[0].label)}</div><h1>${esc(x.title)}</h1>
    <small>${x.sourcePublishedAt?'原文 '+esc(x.sourcePublishedAt.slice(0,10))+'　':''}收录窗口截至 ${time(x)}（北京时间）</small>
    ${m?`<div class="visual">${image(x,true)}<small>${m.creditUrl?source({label:m.credit,url:m.creditUrl}):esc(m.credit)}　${m.licenseUrl?source({label:m.license,url:m.licenseUrl}):esc(m.license)}</small></div>`:''}
    <div class="prose">${x.format==='trend'?paragraphs+'<h2>相关背景</h2>':''}<p>${esc(x.summary)}</p>${x.format==='trend'?'':paragraphs}</div>
    ${chart(x)}
    ${unique.map(t=>`<details><summary>${profile.includes(t)?'公司资料':'名词解释'}　${esc(t.term)}</summary><p>${esc(t.definition)}</p></details>`).join('')}
    <h2>信息来源</h2><div class="sources">${x.sources.map(source).join('')}</div>
    ${more(x)}<h2>继续阅读</h2>${(peers(x)[0]||sorted.find(y=>y!==x&&y.kind===x.kind))?row(peers(x)[0]||sorted.find(y=>y!==x&&y.kind===x.kind)):''}</div>`;
}
const empty = msg => `<div class="empty">${msg}　<a href="#home">返回首页 →</a></div>`;
let route, params, active, previousY=0;
function listing() {
  const search=route==='search';
  const options=(values,field)=>Object.entries(values).map(([key,name])=>
    `<option value="${esc(key)}" ${params.get(field)===key?'selected':''}>${esc(name)}</option>`).join('');
  const choices=search?{'':'全部栏目',news:labels.news,voice:labels.voice,company:labels.company}:
    {'':'全部频道',...Object.fromEntries(sorted.filter(x=>x.channel).map(x=>[x.channel,x.channel]))};
  const dates=Object.fromEntries(sorted.map(x=>[time(x).slice(0,5),time(x).slice(0,5)]));
  const filter=search||route==='news';
  return `<div class="list"><div class="section"><h1>${labels[route]}</h1>
    ${filter?`<button data-action="filters" aria-expanded="${!!params.get('open')}" aria-controls="filters">${icon('filter')}筛选</button>`:''}</div>
    <form>${search?`<label class="searchbox">${icon('search')}<input aria-label="搜索关键词" name="q" type="search" placeholder="搜索新闻、话题、公司或股票代码" value="${esc(params.get('q'))}"></label>`:''}
    ${filter?`<div id="filters" ${params.get('open')?'':'hidden'}><select aria-label="范围" name="scope">${options(choices,'scope')}</select>
    <select aria-label="收录日期" name="day">${options({'':'全部日期',...dates},'day')}</select>
    <label><input type="checkbox" name="unread" ${params.get('unread')?'checked':''}> 只看未读</label></div>`:''}</form>
    <div id="results"></div></div>`;
}
function results() {
  const q=(params.get('q')||'').toLowerCase().trim();
  const scope=params.get('scope'), day=params.get('day');
  if(route==='search'&&!q&&!scope&&!day&&!params.get('unread')){
    $('#results').innerHTML = (state.seen.length?'<h2>最近阅读</h2>'+state.seen.slice(0,3).map(id=>byId.get(id)).filter(Boolean).map(row).join(''):'')+
      '<h2>追踪中的事件</h2>'+events.map(row).join('');
    return;
  }
  const score=x=>x.title.toLowerCase().includes(q)?3:
    JSON.stringify([x.searchTerms,x.companies]).toLowerCase().includes(q)?2:
    [x.summary,x.searchText,x.channel].join(' ').toLowerCase().includes(q)?1:0;
  const list=active.filter(x=>(!q||score(x))&&(!scope||scope===x.kind||scope===x.channel)&&
    (!day||time(x).startsWith(day))&&(!params.get('unread')||!state.seen.includes(x.contentId)));
  if(q) list.sort((a,b)=>score(b)-score(a));
  $('#results').innerHTML=list.length?`<small>${list.length} 篇 · 按北京时间收录${!params.get('open')&&(scope||day||params.get('unread'))?' · 已筛选':''}</small>`+
    list.map(row).join(''):empty(route==='saved'?'点按文章旁的书签即可收藏。':'没有匹配的文章，请调整关键词或筛选条件。');
}
function render(restore=false) {
  $('dialog').close();
  const [path,query]=location.hash.slice(1).split('?');
  const [section,id]=path.split('/');
  route=section||'home';
  params=new URLSearchParams(query);
  const x=route==='event'?events.find(y=>encodeURIComponent(y.eventId)===id):byId.get(id);
  const current=route==='article'?x?.kind:route==='event'?'events':route;
  $('nav').innerHTML=['home','news','voice','company','events'].map(k=>`<a href="#${k}" ${current===k?'aria-current="page"':''}>${labels[k]}</a>`).join('')+
    '<a href="https://zwphhxx.github.io/global-news-digest/?view=assets" target="_blank" rel="noopener" aria-label="行情，打开正式站">行情</a>';
  document.title=(labels[route]||x?.title||'未找到文章')+' · GND';
  let html;
  if(route==='home') html=home();
  else if(route==='events') html='<div class="list"><h1>事件追踪</h1>'+events.map(row).join('')+'</div>';
  else if(route==='article'&&x){
    state.seen=[x.contentId,...state.seen.filter(k=>k!==x.contentId)].slice(0,200);
    persist();
    html=detail(x);
  } else if(route==='event'&&x) html=tracking(x);
  else if(Object.hasOwn(labels,route)) {
    active=route==='saved'?state.saved.map(k=>byId.get(k)).filter(Boolean):
      sorted.filter(y=>route==='search'||y.kind===route);
    html=listing();
  } else html=empty('找不到这篇内容。');
  $('main').innerHTML=html;
  if($('.prose')) annotate(definitions);
  if($('#results'))results();
  $('header').classList.remove('up');
  const pos=restore?history.state:null;
  const focus=pos?.focus&&Array.from(document.links).find(a=>a.hash===pos.focus&&a.tabIndex>=0);
  (focus||(!restore&&$('input[type=search]'))||$('main')).focus({preventScroll:true});
  previousY=pos?.y||0;
  scrollTo(0,previousY);
}
function remember() {
  history.replaceState({...history.state},'', '#'+route+'?'+params);
}
document.addEventListener('input',e=>{
  if(!e.target.form)return;
  const data=new FormData(e.target.form);
  for(const name of ['q','scope','day','unread']) data.get(name)?params.set(name,data.get(name)):params.delete(name);
  remember();
  results();
});
document.addEventListener('submit',e=>{if (e.target.method==='dialog')return;e.preventDefault();document.activeElement.blur()});
document.addEventListener('click',e=>{
  const btn=e.target.closest('button');
  const a=e.target.closest('a[href^="#"]');
  if(a&&!e.defaultPrevented&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey) {
    e.preventDefault();
    history.replaceState({...history.state,y:scrollY,focus:a.hash},'');
    history.pushState({internal:true},'',a.hash);
    render();
    return;
  }
  if(!btn)return;
  const id=btn.dataset.id;
  switch(btn.dataset.action){
    case 'back': if(history.state?.internal)history.back();else $('.brand').click();break;
    case 'filters':
      $('#filters').hidden=!$('#filters').hidden;
      btn.setAttribute('aria-expanded',String(!$('#filters').hidden));
      $('#filters').hidden?params.delete('open'):params.set('open','1');
      remember();results();break;
    case 'theme':state.dark=!state.dark;appearance();persist();break;
    case 'size':state.size=(state.size+1)%3;appearance();toast(['小号','标准','大号'][state.size]);persist();break;
    case 'save': {
      const add=!state.saved.includes(id);
      state.saved=add?[id,...state.saved]:state.saved.filter(k=>k!==id);
      toast(add?'已加入收藏':'已移出收藏');persist();
      if(route==='saved') { active=state.saved.map(k=>byId.get(k)).filter(Boolean);results(); }
      else document.querySelectorAll('[data-action=save]').forEach(b=>{
        if(b.dataset.id===id){b.setAttribute('aria-pressed',String(add));b.setAttribute('aria-label',add?'移出收藏':'收藏文章')}
      });
      break;
    }
  }
});
history.scrollRestoration='manual';
addEventListener('popstate',()=>render(true));
addEventListener('scroll',()=>{
  const y=Math.max(0,scrollY);
  if(Math.abs(previousY-y)<10)return;
  $('header').classList.toggle('up',y>140&&y>previousY);
  previousY=y;
},{passive:true});
appearance();
render();
