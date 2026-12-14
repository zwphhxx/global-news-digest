"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const stream = $("stream"), settings = $("options");
  const store = "gnd.stream.v1", desks = {news:"全球新闻",company:"全球公司",voice:"全球声音"};
  const valid = s => typeof s === "string" && /^[a-z0-9][a-z0-9-]{0,195}$/.test(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const date = t => new Date(t).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
  const link = (url,name) => /^https:\/\//.test(url) ? '<a href="'+esc(url)+'" rel="noopener noreferrer" target="_blank">'+esc(name)+'</a>' : esc(name);
  const button = (action,text,cls="") => '<button class="'+cls+'" data-act="'+esc(action)+'">'+esc(text)+'</button>';
  const get = key => {try {return JSON.parse(localStorage.getItem(key))} catch {return null}};
  const arr = val => Array.isArray(val) ? val : [];
  let memory = get(store);
  if(!memory || typeof memory!=="object") memory={};
  const prefs = {personal:memory.personal === true, favorites:arr(memory.favorites), read:arr(memory.read).filter(valid),
    recent:arr(memory.recent), omit:[],only:"",streak:0,lastTag:null};
  let inventory, items, current, candidate, serial=0, pinned=null, timeout, mode="now", paused=false;
  const save = () => {
    try {localStorage.setItem(store,JSON.stringify({read:prefs.read.slice(-800),recent:prefs.recent,
      personal:prefs.personal,favorites:prefs.favorites,resume:memory.resume}))} catch {}
  };
  const timed = text => {
    $("tip").textContent=text;
    clearTimeout(timeout);
    timeout=setTimeout(()=>$("tip").textContent="",1900);
  };
  const fields = () => [...new Set(inventory.items.flatMap(x=>x.tags))];
  const readURL = id => "./articles/"+id+"/";
  const visibleRead = () => [...new Set([...prefs.read, ...arr(get("gnd.read.v1")).filter(valid)])];
  const list = (other=false,from=current) => chooseReading(inventory.items,from,{...prefs,read:visibleRead()},Date.now(),other);
  const tag = r => esc(r.brief?"机构原文":desks[r.kind])+"　/　"+esc(r.tags[0])+"　 "+date(r.time)+" 收录";
  const json = async path => {
    const response=await fetch(path,{cache:"no-cache"});
    if(!response.ok) throw Error(String(response.status));
    return response.json();
  };
  function fieldsUI() {
    $("personal").checked=prefs.personal;
    $("fields").innerHTML=fields().map(t=>'<button aria-pressed="'+prefs.favorites.includes(t)+'" data-act="favor:'+esc(t)+'">'+esc(t)+'</button>').join("");
  }
  const status = str => {stream.innerHTML='<p class="message" role="status">'+str+'</p>'};
  const empty = () => '<div class="reading-end"><h2>这组内容已读完</h2><p>有新进展时会再次出现。</p>'+
    button("explore","换个领域 →")+"　"+'<a href="./?view=all&amp;r=24h">回到最新新闻</a></div>';
  const root = document.documentElement;
  const systemDark = matchMedia("(prefers-color-scheme: dark)");
  function applyTheme(){
    let theme;
    try { theme=localStorage.getItem("gnd.theme") } catch {}
    root.classList.toggle("dark",theme ? theme==="dark" : systemDark.matches);
  }
  applyTheme();
  systemDark.addEventListener("change",applyTheme);
  const savedKey="global-news-content-saved-v2";
  const bookmark=document.querySelector('[data-act="bookmark"]');
  // Read the shared bookmark format on every edit, preserving legacy import markers.
  function bookmarks(){
    try {
      const raw=localStorage.getItem(savedKey);
      if(raw===null)return {schema:2,items:[],imported:[]};
      const state=JSON.parse(raw);
      if(state.schema===2 && Array.isArray(state.items) && state.items.every(valid) &&
        Array.isArray(state.imported) && state.imported.every(x=>typeof x==="string"))return state;
    } catch {}
    return null;
  }
  function syncBookmark(){
    const saved=!!current && !!bookmarks()?.items.includes(current.id);
    bookmark.setAttribute("aria-pressed",String(saved));
    bookmark.setAttribute("aria-label",saved?"取消收藏":"收藏");
    bookmark.querySelector("span").textContent=saved?"已收藏":"收藏";
  }
  function toggleBookmark(){
    if(!current)return;
    const state=bookmarks();
    if(!state)return timed("无法读取本机收藏，原记录已保留");
    const add=!state.items.includes(current.id);
    state.items=add?[...state.items,current.id]:state.items.filter(id=>id!==current.id);
    try {localStorage.setItem(savedKey,JSON.stringify(state))}
    catch {return timed("无法写入本机收藏")}
    syncBookmark();
    timed(add?"已加入我的收藏":"已取消收藏");
  }
  window.addEventListener("storage",e=>{
    if(!e.key||e.key===savedKey)syncBookmark();
    if(!e.key||e.key==="gnd.theme")applyTheme();
  });
  const arrow='<svg class="arrow" aria-hidden="true" viewBox="0 0 28 18"><path d="M1 9h25m-7-7 7 7-7 7"/></svg>';
  const num = n => String(n).padStart(2,"0");
  const photoPath = /^\/media\/[a-f0-9]{64}\.(?:webp|png|jpe?g)$/;
  const thumbPath = /^\/media\/thumbs\/[a-f0-9]{64}-320\.webp$/;
  const pages=location.hostname==="zwphhxx.github.io";
  const proxy=location.hostname==="global-news-vercel.vercel.app";
  function mediaURL(path){
    if(!photoPath.test(path)&&!thumbPath.test(path))return "";
    // Private mirrors ship all photos locally. Only public exports offload media.
    if(!pages&&!proxy)return "."+path;
    const media=inventory.media;
    const via=media?.paths?.[path]??media?.default;
    const base=via==="base"||via==="backup"?media[via]:"";
    if(/^https:\/\/[a-z0-9.-]+(?:\/[a-z0-9_-]+)*$/i.test(base))return base+path;
    return (proxy?"./pending":".")+path;
  }
  function previewImage(row,full=false){
    if(navigator.connection?.saveData)return "";
    const src=mediaURL(row.thumb)||(full&&mediaURL(row.photo));
    return src?'<img class="thumb" loading="lazy" fetchpriority="low" src="'+esc(src)+'" alt="">':"";
  }
  function photoKind(pic){
    return pic.kind==="editorial-illustration"?"AI 插画":pic.kind?.startsWith("reference")?"资料图":
      pic.kind==="event-photo"?"现场图":"配图";
  }
  function figure(item){
    const pic=item.media?.cover;
    if(!photoPath.test(pic?.url))return "";
    const label=photoKind(pic);
    const caption=pic.label || pic.alt || item.title;
    const labelled=caption.includes(label) || (label==="AI 插画" && /^AI.*插[图画]/i.test(caption));
    return '<figure><img fetchpriority="high" alt="'+esc(pic.alt||"")+'" src="'+esc(mediaURL(pic.url))+'"><figcaption>'+
      esc(labelled?caption:label+" · "+caption)+
      (pic.credit?"　"+link(pic.creditUrl,pic.credit):"")+(pic.license?" · "+link(pic.licenseUrl,pic.license):"")+
      (pic.modifications?" · "+esc(pic.modifications):"")+'</figcaption></figure>';
  }
  function imageFailed(img){
    const path=img.src.match(/\/media\/(?:thumbs\/)?[^/]+$/)?.[0];
    if(path && (pages||proxy) && !img.dataset.retried && mediaURL(path)){
      img.dataset.retried="yes";
      img.src=(proxy?"https://zwphhxx.github.io/global-news-media":"https://global-news-vercel.vercel.app")+path;
      return;
    }
    if(img.classList.contains("discovery-image")){
      img.parentElement.querySelector(".photo-name")?.remove();
    }
    const hero=img.closest(".immersive,.cover");
    if(!hero || img.classList.contains("thumb")){img.remove();return}
    hero.classList.add("plain");
    hero.querySelector('[data-act="photo"]')?.remove();
    img.closest("figure")?.remove();
  }
  stream.addEventListener("error",e=>{if(e.target.tagName==="IMG")imageFailed(e.target)},true);

  const groupSize=5;
  let group=[];
  function drawSteps(candidates){
    const pos=group.indexOf(current.id);
    group=pos<0?[current.id]:group.slice(0,pos+1);
    group.push(...candidates.slice(0,groupSize-group.length).map(c=>c.row.id));
    const at=group.indexOf(current.id);
    $("position").innerHTML='<b>'+num(at+1)+'</b> / '+num(group.length);
    $("position").setAttribute("aria-label","目录与阅读偏好，第"+(at+1)+"篇，共"+group.length+"篇");
    $("steps").innerHTML=group.map((id,i)=>'<button data-act="step:'+id+'" aria-label="第'+(i+1)+'篇，'+
      esc(items.get(id).title)+'"'+(i===at?' aria-current="step"':'')+'></button>').join("");
  }
  function renderNext(other=false) {
    const end=$("next");
    if(!end || !current)return;
    // A jump over an earlier segment must not immediately recommend it again.
    const ranked=list(other);
    const earlier=group.includes(current.id)?group.slice(0,group.indexOf(current.id)):[];
    const candidates=ranked.filter(c=>!earlier.includes(c.row.id));
    if(!candidates.length && ranked.length){group=[];candidates.push(...ranked)}
    drawSteps(candidates);
    candidate=candidates[0];
    pinned?.remove();pinned=null;
    if(!candidate){
      $("preview").innerHTML=button("explore","换个领域 →");
      end.innerHTML=empty();
      return;
    }
    const {row,reason}=candidate;
    $("preview").innerHTML='<button data-act="next" aria-label="下一篇，'+esc(row.title)+'">'+previewImage(row,true)+
      '<span>下一篇<span class="topic">　/　'+esc(row.tags[0])+'</span><strong>'+esc(row.title)+'</strong></span>'+arrow+'</button>';
    end.innerHTML='<div class="label">'+esc(reason)+'</div>'+button("next",row.title+" →","next")+
      '<div class="topline"><small>'+tag(row)+'</small>'+(candidates.length>1?button("different","换个话题"):"")+'</div>';
    if(!navigator.connection?.saveData){
      pinned=document.createElement("link");
      pinned.rel="prefetch";pinned.as="fetch";pinned.href=readURL(row.id)+"item.json";
      document.head.append(pinned);
    }
  }
  let originalPrefs;
  const preferenceKey=()=>JSON.stringify([prefs.personal,prefs.favorites,prefs.read]);
  function openMenu(){
    originalPrefs=preferenceKey();
    $("toc").innerHTML=current?group.map((id,i)=>'<button data-act="step:'+id+'"'+
      (id===current.id?' aria-current="step"':'')+'><b>'+num(i+1)+'</b>'+esc(items.get(id).title)+'</button>').join(""):"";
    fieldsUI();
    settings.showModal();
    settings.scrollTop=0;
  }
  function fitImage(img) {
    const fit=()=>{
      if(!img.naturalWidth)return;
      const caption=img.closest("figure").querySelector("figcaption");
      const painted=Math.min(img.clientWidth,img.clientHeight*img.naturalWidth/img.naturalHeight);
      if(painted>0)caption.style.width=painted+"px";
    };
    img.addEventListener("load",fit);
    fit();
  }
  window.addEventListener("resize",()=>document.querySelectorAll(".cover img").forEach(img=>{
    const caption=img.closest("figure").querySelector("figcaption");
    if(img.naturalWidth)caption.style.width=Math.min(img.clientWidth,img.clientHeight*img.naturalWidth/img.naturalHeight)+"px";
  }));
  function minutes(data){
    const text=arr(data.reading?.blocks).flatMap(b=>arr(b.rows)).flatMap(r=>arr(r.text)).join("");
    return "约 "+Math.max(1,Math.ceil(((data.item.summary||"")+text).length/400))+" 分钟";
  }
  const words = typeof Intl.Segmenter==="function" ? new Intl.Segmenter("zh",{granularity:"word"}) : null;
  // Keep Chinese names and amounts together while allowing long tokens to wrap.
  function typeset(text){
    const unit=s=>'<span class="unit">'+esc(s)+'</span>';
    const segment=s=>words?Array.from(words.segment(s),({segment:w})=>
      w.length>1&&w.length<9?unit(w):esc(w)).join(""):esc(s);
    return String(text||"").split(/(\d[\d,.]*(?:万亿|亿|万)?(?:美元|欧元|港元|亿元|元|个月|年|月|日|家|人|%|％)|准备金|购债|人工智能|半导体|首期|重启)/gu)
      .map((s,i)=>i%2?unit(s):segment(s)).join("")
      // A closing mark cannot start a new line after an inline-block word.
      .replace(/<\/span>([，。！？、：；）】》”’…]+)/gu,"$1</span>");
  }
  function standfirst(text){
    const lead=String(text||"").trim();
    const sentence=lead.match(/^.{20,60}?[。！？]/u);
    return typeset(lead.length>56&&sentence?sentence[0]:lead);
  }
  function magazineCover(data,row){
    const fig=figure(data.item);
    return '<section class="cover'+(fig?'':' plain')+'">'+fig+'<div><div class="label">封面故事　 /　'+esc(row.tags[0])+
      '</div><h2>'+typeset(row.title)+'</h2><p class="lead">'+esc(data.item.summary)+'</p><div class="actions">'+
      button("open:"+row.id,"阅读封面故事　→","primary")+'<small>'+minutes(data)+'</small></div></div></section>';
  }
  function immersive(data,row,actionText){
    const item=data.item, fig=figure(item);
    const label=fig?'<button data-act="photo" aria-haspopup="dialog" title="查看原图与署名">'+
      photoKind(item.media.cover)+'</button>':"";
    const length=Array.from(row.title).length;
    const size=length>32?"long":length>20?"medium":"";
    return '<section class="immersive'+(fig?'':' plain')+'">'+fig+
      '<div class="headline"><div class="kicker">'+esc(row.brief?"机构原文":desks[row.kind])+
      '<span>/</span>'+esc(row.tags[0])+label+'</div><h1 class="'+size+'">'+typeset(row.title)+'</h1>'+
      '<p>'+standfirst(item.summary)+'</p></div>'+
      '<div class="start"><button data-act="copy"><span>'+esc(actionText)+'</span>'+arrow+
      '<span class="swipe">上滑阅读</span></button><span>'+minutes(data)+'</span></div>'+
      '<button id="position" data-act="options" aria-haspopup="dialog"></button>'+
      '<div class="progress" id="steps" role="group" aria-label="本组阅读进度"></div>'+
      '<div id="preview"></div></section>';
  }
  // Each sidebar belongs to this response. No second fetch or synthetic data.
  function readingContext(data) {
    const {item,reading:r={},body={}}=data;
    const sections=[];
    const text=s=>typeof s==="string" && s.trim();
    const sourceURLs=arr(item.sources).map(s=>s?.url);
    const cite=refs=>[...new Set(arr(refs))].filter(u=>text(u)&&/^https:\/\/[^/\s]/.test(u)&&sourceURLs.includes(u))
      .map(u=>link(u,"来源 "+(sourceURLs.indexOf(u)+1)+" ↗")).join("　");
    function add(title,content,proof=""){
      if(text(title)&&content)sections.push('<section><h2>'+esc(title)+'</h2>'+content+
        (proof?'<div class="proof">'+proof+'</div>':'')+'</section>');
    }
    const v=r.visual;
    if(v?.title && v.caption && cite([v.source])){
      let figure="", proof=cite([v.source]);
      if(typeof v.diagram==="string" && /^(?:radiant|colombia-venezuela|atlas-[a-z-]+)$/.test(v.diagram)){
        const path="./diagrams/"+v.diagram+".svg";
        figure='<a href="'+path+'" target="_blank" rel="noopener"><img src="'+path+'" alt="'+esc(v.title)+'，查看大图"></a>';
        if(v.diagram!=="radiant")proof+='　'+link("https://www.naturalearthdata.com/","底图 Natural Earth ↗");
      }else if(!v.diagram){
        const series=arr(v.series);
        if(series.length && series.every(s=>text(s?.label)&&arr(s.bars).length>=2 &&
          s.bars.every(row=>text(row?.[0])&&Number.isFinite(row[1])&&row[1]>=0))){
          // Keep the same scale for comparable panels. Values are already in display units.
          const max=Math.max(...series.flatMap(s=>s.bars.map(row=>row[1])));
          if(max>0)figure=series.map((s,n)=>{
            const bars=s.bars.map(([label,value])=>'<li><span>'+esc(label)+'</span><b>'+esc(value)+esc(s.unit)+'</b>'+
              '<meter aria-hidden="true" min="0" max="'+max+'" value="'+value+'"></meter></li>').join("");
            const content='<ol class="bars">'+bars+'</ol>';
            const heading=esc(s.label)+(s.headline&&s.headline!==s.label?'　'+esc(s.headline):"");
            return series.length===1?'<strong>'+heading+'</strong>'+content:
              '<details'+(n?'':' open')+'><summary>'+esc(s.label)+(s.headline?'　'+esc(s.headline):'')+'</summary>'+content+'</details>';
          }).join("");
        }
      }
      if(figure)add(v.title,'<figure>'+figure+'<figcaption>'+esc(v.caption)+'</figcaption></figure>',proof);
    }
    const timeline=r.timeline;
    if(timeline?.title){
      const dates=arr(timeline.rows).map(row=>{
        const proof=cite(row?.refs);
        return proof&&text(row.label)&&text(row.text)?'<li><strong>'+esc(row.label)+'</strong><p>'+esc(row.text)+
          '</p><div class="proof">'+proof+'</div></li>':"";
      }).filter(Boolean);
      if(dates.length>=2)add(timeline.title,'<ol class="dates">'+dates.join("")+'</ol>');
    }
    const d=r.diagram;
    if(d?.title && cite(d.refs)){
      const steps=arr(d.steps).filter(pair=>text(pair?.[0])&&text(pair[1]))
        .map(([key,value])=>'<li><strong>'+esc(key)+'</strong><p>'+esc(value)+'</p></li>');
      if(steps.length>=2)add(d.title,'<ol class="'+(d.kind==="flow"?"flow":"compare")+'">'+steps.join("")+'</ol>',cite(d.refs));
    }
    // Preserve the filing's original units, period and qualifications.
    if(!v && item.kind==="company"){
      const numbers=arr(body.numbers).filter(n=>text(n?.label)&&text(n.display)&&cite([n.sourceUrl]));
      const rows=numbers.map(n=>[n.label,n.display,n.period]);
      const refs=numbers.map(n=>n.sourceUrl);
      if(!rows.length){
        rows.push(...arr(r.companyBrief?.figures).filter(pair=>text(pair?.[0])&&text(pair[1])));
        refs.push(arr(item.sources).find(s=>s?.role==="primary")?.url);
      }
      if(rows.length && cite(refs))add("公告数据",'<dl>'+rows.map(([name,value,period])=>
        '<div><dt>'+esc(name)+'</dt><dd>'+esc(value)+(period?'<small>'+esc(period)+'</small>':'')+'</dd></div>').join("")+'</dl>',cite(refs));
    }
    const compact=s=>String(s||"").normalize("NFKC").replace(/[\s，。！？、；：,.!?:;“”‘’]/gu,"");
    const blocks=arr(r.blocks);
    let seen=compact(item.summary)+blocks.flatMap(b=>arr(b?.rows).flatMap(row=>arr(row?.text))).map(compact).join("");
    for(const part of [r.primer,r.answer]){
      if(!text(part?.text))continue;
      const copy=compact(part.text);
      if(!copy||seen.includes(copy))continue;
      const proof=/^https:\/\/(?:en|zh)\.wikipedia\.org\/wiki\/.+/.test(part.wiki)?
        link(part.wiki,"维基百科 ↗"):cite(part.refs);
      if(!proof)continue;
      const question=part.question && !blocks.some(b=>compact(b?.heading)===compact(part.question));
      add(part===r.primer?(part.term||"事件背景"):(question?part.question:"关键解释"),'<p>'+esc(part.text)+'</p>',proof);
      seen+=copy;
    }
    const series=data.series, id=item.contentId;
    const steps=arr(series?.steps).filter(s=>valid(s?.contentId)&&text(s.title));
    const pathLink=s=>'<a href="'+(items.has(s.contentId)?'./read.html?start='+s.contentId:readURL(s.contentId))+'">'+esc(s.title)+'</a>';
    if(steps.length>=2 && steps.some(s=>s.contentId===id)){
      const links=steps.map(s=>{
        const when=Number.isFinite(Date.parse(s.windowEnd))?'<small>'+esc(date(s.windowEnd))+' 收录</small>':'';
        const current=s.contentId===id;
        return '<li'+(current?' aria-current="step"':'')+'>'+when+(current?'<strong>'+esc(s.title)+'</strong>':pathLink(s))+'</li>';
      });
      add(series.label,'<ol class="dates">'+links.join("")+'</ol>');
    }else{
      const others=arr(data.related).filter(s=>valid(s?.contentId)&&s.contentId!==id&&text(s.title));
      if(others.length)add("同一事件",others.map(s=>'<p>'+pathLink(s)+'</p>').join(""));
      else if(valid(item.topicId)&&text(item.topicLabel))
        add("专题追踪",'<a href="./?topic='+item.topicId+'">'+esc(item.topicLabel)+' →</a>');
    }
    if(!sections.length && item.kind==="voice"){
      // Only link evidence that belongs to the current article's published source list.
      const shown=new Set();
      function evidence(url,label){
        if(!text(url)||!sourceURLs.includes(url)||shown.has(url)||!/^https:\/\/[^\s\\]+$/.test(url))return "";
        try {
          const ref=new URL(url);
          if(ref.username||ref.password||!ref.hostname)return "";
        } catch {return ""}
        shown.add(url);
        return link(url,label+" ↗");
      }
      if(body.kind==="trend"){
        const observations=[];
        for(const row of arr(body.searchObservations)){
          const stamp=row?.rankTimestamp;
          if(!text(row?.platform)||!text(row.region)||!text(stamp)||!/(?:Z|[+-]\d\d:\d\d)$/.test(stamp)||
             !Number.isFinite(Date.parse(stamp)))continue;
          const source=evidence(row.url,row.region+" · "+row.platform);
          if(source)observations.push('<p>'+source+'<small>榜单时间　'+esc(date(stamp))+'（北京时间）</small></p>');
          if(observations.length===4)break;
        }
        if(observations.length)add("热榜记录",observations.join(""));
      }else if(body.kind==="discussion" && body.discussionEvidence){
        const d=body.discussionEvidence;
        const comments=arr(d.comments).map(c=>evidence(c?.url,text(c?.actor)?c.actor+" 的评论":"评论原文")).filter(Boolean).slice(0,2);
        if(comments.length){
          const links=[evidence(d.originalUrl,"讨论引用的原文"),...comments,evidence(d.threadUrl,"完整讨论")];
          add("讨论出处",links.filter(Boolean).map(a=>'<p>'+a+'</p>').join(""));
        }
      }
    }
    return sections.join("");
  }
  function article(data,row){
    const {item,reading}=data;
    const blocks=arr(reading?.blocks).map(b=>(b.heading?'<h2>'+esc(b.heading)+'</h2>':'')+
      arr(b.rows).flatMap(x=>arr(x.text)).map(t=>'<p>'+esc(t)+'</p>').join("")).join("");
    const brief = data.body?.sourceBrief, source = item.sources?.[0];
    const citation = brief && source && item.sourcePublishedAt ?
      '<aside class="origin"><small>'+esc(source.label)+'　'+date(item.sourcePublishedAt)+' 发布</small>'+
      (brief.translated?'<p lang="en">'+esc(brief.title)+'</p>':'')+
      link(source.url,"阅读机构原文 ↗")+'</aside>' : "";
    const sourceList=arr(item.sources).map(s=>'<li>'+link(s.url,s.label||s.url)+'</li>').join("");
    const notes=row.terms.map((t,index)=>{
      const g=inventory.notes[t];
      if(!g) return "";
      return '<details'+(!blocks && index===0?' open':'')+'><summary>'+esc(t)+'</summary><p>'+esc(g.text)+'</p>'+
        (g.example?'<p>'+esc(g.example)+'</p>':'')+link(g.url,"词条出处 ↗")+"</details>";
    }).join("");
    const context=readingContext(data);
    return immersive(data,row,citation?"查看原文出处":blocks?"开始阅读":context||notes?"了解背景":"查看来源")+
      '<article id="body" tabindex="-1"'+(context?' class="with-context"':'')+'>'+
      '<div class="topline"><small>'+tag(row)+'</small>'+button("now","返回封面 ↑")+'</div>'+
      '<div class="story-copy"><h2 class="article-title">'+esc(row.title)+'</h2>'+
      '<p class="intro">'+esc(item.summary)+'</p>'+citation+blocks+'</div>'+
      (context?'<aside class="reading-context" aria-label="延伸阅读">'+context+'</aside>':'')+
      '<div class="article-tail">'+(notes?'<div class="notes">随文读懂'+notes+'</div>':'')+
      (citation && item.sources.length===1?'':'<details><summary>报道依据与原文</summary><ol>'+sourceList+'</ol></details>')+
      '<div class="actions"><a href="'+readURL(row.id)+'">完整报道与修订记录 →</a>'+button("explore","探索其他领域")+
      '</div></div></article><section id="next" class="reading-end"></section>';
  }
  function nav(type) {
    progressObserver.disconnect();
    mode=type;
    $("reading-progress").value=0;
    document.body.dataset.mode=mode;
    document.body.classList.remove("on-cover","reading");
    pinned?.remove();pinned=null;
    for (const b of document.querySelectorAll("nav button"))b.setAttribute("aria-current",String(b.dataset.act===mode));
  }
  function remember() {
    if(!current || mode!=="now" || !$("body") || paused) return;
    memory.resume={id:current.id,y:Math.round(scrollY),group,only:prefs.only};
    save();
    history.replaceState(memory.resume,"");
  }
  function headerState(){
    document.body.classList.toggle("on-cover",!!current && scrollY<32);
    if(!current)return;
    const article=$("body");
    // The full-screen cover does not count as reading the article.
    const start=article.offsetTop-document.querySelector("header").offsetHeight-12;
    const end=article.offsetTop+article.offsetHeight-innerHeight;
    $("reading-progress").value=scrollY<=0?0:scrollY>=end-1?100:
      Math.floor(100*Math.max(0,scrollY-start)/Math.max(1,end-start));
  }
  window.addEventListener("resize",headerState);
  const progressObserver=new ResizeObserver(headerState);
  async function show(row,restore=0,replace=false,sequence=[]) {
    if(mode!=="now"&&!replace)saveDirectory();
    remember();
    const request=++serial;
    paused=false;
    nav("now");
    current=null;candidate=null;
    if(!row){stream.innerHTML=empty();return}
    status("正在读取报道…");
    try {
      const data=await json(readURL(row.id)+"item.json");
      if(request!==serial)return;
      if(data.schema!=="CONTENT_BODY_V1" || data.item?.contentId!==row.id || data.item.canonicalId ||
        data.item.withdrawn || data.item.windowEnd!==row.time)throw Error("文章已更新");
      stream.innerHTML=article(data,row);
      current=row;
      progressObserver.observe($("body"));
      document.body.classList.add("reading");
      syncBookmark();
      group=arr(sequence).filter(id=>items.has(id)).slice(0,groupSize);
      prefs.read=[...prefs.read.filter(id=>id!==row.id),row.id].slice(-800);
      prefs.streak=prefs.lastTag===row.tags[0]?prefs.streak+1:1;
      prefs.lastTag=row.tags[0];
      renderNext();
      memory.resume={id:row.id,y:restore,group,only:prefs.only};
      save();
      const url="./read.html?start="+row.id;
      history[replace?"replaceState":"pushState"](memory.resume,"",url);
      document.title=row.title+" · GND";
      stream.focus({preventScroll:true});
      window.scrollTo(0,restore);
      headerState();
    }catch{
      if(request===serial)status('当前报道暂时不可用。'+button("retry","重新载入")+'　<a href="./">返回首页</a>');
    }
  }
  function knowledge() {
    const cards = arr(inventory.digest).map(t=>{
      const note=inventory.notes[t];
      const match=inventory.items.find(r=>r.terms.includes(t));
      if(!note||!match)return "";
      return '<details><summary>'+esc(t)+'</summary><p>'+esc(note.text)+'</p>'+
        (note.example?'<p>'+esc(note.example)+'</p>':"")+link(note.url,"词条出处 ↗")+
        button("open:"+match.id,"结合报道读 · "+match.title,"story")+"</details>";
    }).join("");
    return cards ? '<section><h2>随刊词条</h2>'+cards+'</section>' : "";
  }

  const narrow=matchMedia("(max-width: 880px)");
  let directory=null;
  function filters(active,isExplore){
    const all=fields();
    const first=[...(prefs.personal?prefs.favorites:[]),"科技","经济","商业"].filter(t=>all.includes(t));
    const top=[...new Set(first)].slice(0,3);
    const choices=isExplore?["",...top,"saved",...all.filter(t=>!top.includes(t))]:["",...all];
    return '<div class="tags" aria-label="选择领域">'+choices.map(t=>
      '<button data-act="only:'+esc(t)+'" aria-pressed="'+(t===active)+'">'+
      esc(t==="saved"?"已收藏":t||(isExplore?"为你":"全部"))+'</button>').join("")+'</div>';
  }
  function discoveryMeta(row){
    const topic=prefs.only && row.tags.includes(prefs.only)?prefs.only:row.tags[0];
    return esc(topic)+(row.minutes?"　/　"+row.minutes+" 分钟":"");
  }
  function discoveryCard(row,large=false){
    const src=mediaURL(navigator.connection?.saveData?row.thumb:large?row.photo:row.thumb||row.photo);
    const image=src?'<img class="discovery-image" src="'+esc(src)+'" alt="" '+
      (large?'fetchpriority="high"':'loading="lazy"')+'>':"";
    const type=esc(row.brief?"机构原文":desks[row.kind]);
    const photo=src&&row.photoLabel?'<span class="photo-name">'+esc(row.photoLabel)+'</span>':"";
    const title='<strong>'+typeset(row.title)+'</strong>';
    const act='data-act="open:'+row.id+'"';
    if(large){
      return '<button class="discover-lead" '+act+'>'+image+
        '<span class="feature-label">'+(directory.filter==="saved"?"已收藏":type)+'　/　'+esc(prefs.only||row.tags[0])+'</span>'+
        title+'<span class="feature-foot">'+(row.minutes?row.minutes+' 分钟　·　':"")+esc(date(row.time))+
        ' 收录'+photo+'</span><span class="circle">'+arrow+'</span></button>';
    }
    return '<button class="story" '+act+'><span class="tile"><span>'+type+'</span>'+image+photo+
      '</span><span><small>'+discoveryMeta(row)+'</small>'+title+'</span></button>';
  }
  function rowButton(row){
    const image=previewImage(row);
    // Keep row geometry stable even if a lazy thumbnail is offloaded or fails.
    const tile=image?'<span class="story-media" aria-hidden="true">'+esc(desks[row.kind])+image+'</span>':"";
    return '<button class="story" data-act="open:'+row.id+'">'+tile+
      '<small>'+tag(row)+'</small><strong>'+esc(row.title)+'</strong></button>';
  }
  function drawAlternatives(){
    const side=$("alternatives");
    if(!side)return;
    const rows=directory.rows, n=narrow.matches?2:3;
    const others=rows.slice(1,1+n);
    side.innerHTML=others.length?'<div class="alt-head"><h2>'+(directory.filter?"接着读":"换个话题")+
      '</h2>'+(rows.length>1+n?button("swap","换一组"):"")+'</div>'+
      '<div class="alt-grid" aria-live="polite">'+others.map(r=>discoveryCard(r)).join("")+'</div>':"";
    const rest=rows.slice(1+n);
    $("more-stories").innerHTML=rest.slice(0,directory.count).map(rowButton).join("");
    $("load-stories").hidden=rest.length<=directory.count;
  }
  function discovery(){
    const {rows,filter}=directory;
    const saved=filter==="saved";
    let body;
    if(rows.length){
      body='<div class="discover-layout'+(rows.length===1?' single':'')+'">'+discoveryCard(rows[0],true)+
        '<section class="alternatives" id="alternatives"></section></div>'+
        '<section class="discover-more"><div class="grid" id="more-stories"></div>'+
        '<button id="load-stories" data-act="more">更多发现 '+arrow+'</button></section>';
    }else{
      body='<section class="nothing"><h2>'+(saved?'近期选读里还没有收藏':'这个领域的近期选读已读完')+
        '</h2>'+button("only:","看看其他报道 →")+'</section>';
    }
    return '<section class="catalog discovery"><div class="discover-head"><h1>今天想读什么？</h1>'+
      filters(filter,true)+'</div>'+body+(saved?'<a class="all-saved" href="./?view=saved">查看全部收藏 →</a>':knowledge())+'</section>';
  }
  function magazine(){
    const resume=directory.showResume && items.get(memory.resume?.id);
    return '<section class="catalog"><div class="topline"><h1>本期选读 <span>THE EDITION</span></h1><small>'+
      esc(date(inventory.asOf))+' 更新</small></div><div id="feature"></div>'+
      (resume?button("resume","上次读到　"+resume.title,"label"):"")+filters(directory.filter,false)+
      '<div class="grid">'+directory.rows.slice(0,12).map(rowButton).join("")+'</div>'+
      (!directory.rows.length?'<p>此范围暂无更多未读内容。可选择其他领域或查看<a href="./?view=all&amp;r=24h">全部新闻</a>。</p>':'')+
      knowledge()+'</section>';
  }
  function fillFeature(first,ver,y){
    json(readURL(first.id)+"item.json").then(data=>{
      if(ver!==serial || data.item?.contentId!==first.id || data.item.canonicalId ||
        data.item.withdrawn || data.item.windowEnd!==first.time)return;
      stream.querySelector(".grid").firstElementChild?.remove();
      $("feature").innerHTML=magazineCover(data,first);
      const img=$("feature").querySelector("img");
      if(img)fitImage(img);
      if(y){
        const restore=()=>{if(ver===serial)window.scrollTo(0,y)};
        // A failed request can be marked complete before its error event removes
        // the figure. Restore after that event as well as on a cached success.
        if(img&&!img.naturalWidth){
          img.addEventListener("load",restore,{once:true});
          img.addEventListener("error",restore,{once:true});
        }
        restore();
      }
    }).catch(()=>{});
  }
  // Store identifiers so Back restores the selected issue and topic order.
  function saveDirectory(push=false){
    if(mode==="now"||!directory)return;
    const {rows,filter,count}=directory;
    const state={mode,filter,count,showResume:directory.showResume,order:rows.map(r=>r.id),y:Math.round(scrollY)};
    const url="./read.html?mode="+mode+(filter?"&topic="+encodeURIComponent(filter):"");
    history[push?"pushState":"replaceState"](state,"",url);
  }
  function catalog(type,filter="",push=false,restore=null){
    remember();
    serial++;current=null;candidate=null;
    nav(type);
    const explore=type==="explore";
    if(!fields().includes(filter)&&!(explore&&filter==="saved"))filter="";
    prefs.only=filter==="saved"?"":filter;
    prefs.omit=[];
    let rows;
    if(filter==="saved"){
      rows=(bookmarks()?.items||[]).slice().reverse().map(id=>items.get(id)).filter(Boolean);
    }else{
      rows=list(false,null).map(c=>c.row);
      if(explore)rows=discoveryOrder(rows,!!filter);
      else{
        const photo=rows.slice(0,6).findIndex(r=>r.photo);
        if(photo>0)rows.unshift(...rows.splice(photo,1));
      }
    }
    if(restore?.order && filter!=="saved"){
      const before=arr(restore.order).map(id=>items.get(id)).filter(Boolean);
      const prior=new Set(before.map(r=>r.id));
      rows=before.concat(rows.filter(r=>!prior.has(r.id)));
    }
    // On a first visit, inserting a new resume row on Back moves every headline.
    // Keep the existing layout until the next explicit visit to this issue.
    const showResume=restore?.showResume??items.has(memory.resume?.id);
    directory={rows,filter,showResume,count:restore?.count||0};
    document.title=(explore?"探索":"本期选读")+" · GND";
    stream.innerHTML=explore?discovery():magazine();
    if(explore)drawAlternatives();
    const y=restore?.y||0;
    if(!explore&&rows[0])fillFeature(rows[0],serial,y);
    const bar=stream.querySelector(".tags"), selected=bar.querySelector('[aria-pressed="true"]');
    if(selected)bar.scrollLeft=Math.max(0,selected.offsetLeft-bar.offsetLeft-(bar.clientWidth-selected.clientWidth)/2);
    stream.focus({preventScroll:true});
    window.scrollTo(0,y);
    saveDirectory(push);
  }
  narrow.addEventListener("change",()=>{if(mode==="explore")drawAlternatives()});
  function action(value) {
    const [key,arg]=value.split(":");
    if(key==="retry"){location.reload();return}
    if(!inventory)return;
    if(key==="options")openMenu();
    if(key==="bookmark")toggleBookmark();
    if(key==="photo"){
      const figure=stream.querySelector(".immersive figure");
      if(figure){
        $("credit").replaceChildren(figure.cloneNode(true));
        $("photo").showModal();
      }
    }
    if(key==="step" && group.includes(arg)){
      if(settings.open)settings.close();
      if(current?.id===arg)window.scrollTo(0,0);
      else show(items.get(arg),0,false,group);
    }
    if(key==="clear"){
      group=[];
      prefs.personal=false;prefs.favorites=[];prefs.read=[];prefs.recent=[];prefs.streak=0;prefs.lastTag=null;prefs.omit=[];prefs.only="";
      memory={};paused=true;save();settings.close();timed("已清除本机连续阅读记录");
    }
    if(key==="favor"&&fields().includes(arg)){
      prefs.personal=true;
      prefs.favorites=prefs.favorites.includes(arg)?prefs.favorites.filter(t=>t!==arg):[...prefs.favorites,arg];
      fieldsUI();save();
    }
    if(key==="only")catalog(mode,arg);
    if(key==="explore"||key==="magazine"){
      if(key!==mode&&mode!=="now")saveDirectory();
      catalog(key,"",key!==mode);
    }
    if(key==="swap"&&mode==="explore"){
      const rows=directory.rows;
      rows.push(...rows.splice(1,narrow.matches?2:3));
      drawAlternatives();
      saveDirectory();
      stream.querySelector("[data-act=swap]")?.focus({preventScroll:true});
    }
    if(key==="more"&&mode==="explore"){
      const visible=directory.count;
      directory.count+=8;
      drawAlternatives();
      const added=$("more-stories").children[visible];
      added?.focus({preventScroll:true});
      added?.scrollIntoView({block:"nearest"});
      saveDirectory();
    }
    if(key==="open")show(items.get(arg));
    if(key==="now"||key==="resume"){
      const last=items.get(memory.resume?.id);
      if(current)window.scrollTo(0,0);
      else{
        prefs.only=last?memory.resume.only||"":"";
        show(last||list(false,null)[0]?.row,last?memory.resume.y:0,false,memory.resume?.group);
      }
    }
    if(key==="different"&&candidate){prefs.omit.push(candidate.row.id);renderNext(true)}
    if(key==="copy"){
      $("body")?.focus({preventScroll:true});
      $("body")?.scrollIntoView();
    }
    if(key==="next"&&candidate) {
      if(prefs.personal&&current)prefs.recent=[...current.tags,...prefs.recent].slice(0,6);
      show(candidate.row,0,false,group.includes(candidate.row.id)?group:[]);
    }
  }
  // A deliberate second upward swipe at the end can advance, never scroll-jump on its own.
  let swipe=null,scrollTimer;
  window.addEventListener("scroll",()=>{
    headerState();
    clearTimeout(scrollTimer);
    scrollTimer=setTimeout(remember,240);
  },{passive:true});
  document.addEventListener("touchstart",e=>{
    swipe=null;
    if(e.touches.length!==1||!current||!candidate||document.querySelector("dialog[open]")||e.target.closest("a,button,input,summary"))return;
    if(!window.getSelection()?.toString() && scrollY+innerHeight>=document.documentElement.scrollHeight-8)
      swipe={y:e.touches[0].clientY,x:e.touches[0].clientX,id:current.id};
  },{passive:true});
  document.addEventListener("touchend",e=>{
    const start=swipe;
    swipe=null;
    if(!start||current?.id!==start.id||!candidate||settings.open||!e.changedTouches.length)return;
    const point=e.changedTouches[0];
    if(start.y-point.clientY>85&&Math.abs(start.x-point.clientX)<55)action("next");
  },{passive:true});
  document.addEventListener("click",e=>{
    const control=e.target.closest("[data-act]");
    if(control)action(control.dataset.act);
  });
  document.addEventListener("keydown",e=>{
    if(!current || scrollY>20 || e.defaultPrevented || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey ||
       document.querySelector("dialog[open]") || e.target.closest("input,textarea,summary,select"))return;
    const at=group.indexOf(current.id);
    if(e.key==="ArrowRight" && candidate){e.preventDefault();action("next")}
    if(e.key==="ArrowLeft" && at>0){e.preventDefault();action("step:"+group[at-1])}
  });
  $("personal").onchange=e=>{prefs.personal=e.target.checked;save()};
  settings.onclose=()=>{
    $("toc").replaceChildren();
    if(originalPrefs===preferenceKey())return;
    if(mode==="now")renderNext();
    else catalog(mode,directory?.filter||"");
  };
  $("photo").onclose=()=>$("credit").replaceChildren();
  window.addEventListener("pagehide",remember);
  window.addEventListener("popstate",e=>{
    clearTimeout(scrollTimer);
    current=null;
    if(["explore","magazine"].includes(e.state?.mode)){
      catalog(e.state.mode,e.state.filter,false,e.state);
      return;
    }
    prefs.only=e.state?.only||"";
    show(items.get(e.state?.id || new URLSearchParams(location.search).get("start")),e.state?.y||0,true,e.state?.group);
  });
  history.scrollRestoration="manual";
  json("./reading-supply.json").then(data=>{
    if(data.schema!==1||!data.items.every(r=>valid(r.id)))throw Error("index");
    inventory=data;items=new Map(data.items.map(i=>[i.id,i]));
    const query=new URLSearchParams(location.search), start=query.get("start"),after=query.get("after");
    const last=items.get(memory.resume?.id);
    if(!start&&!after&&["magazine","explore"].includes(query.get("mode"))){
      catalog(query.get("mode"),query.get("topic")||"");
      return;
    }
    if(after)prefs.read.push(after);
    if(!after&&!start&&last)prefs.only=memory.resume.only||"";
    const first=after?list(false,items.get(after)||null)[0]?.row:
      items.get(start)||last||items.get(data.lead)||list()[0]?.row;
    if(start&&!items.has(start))timed("该篇未在近期选读中，已切换到可读内容");
    const returning=first && first===last && !after;
    show(first,returning?memory.resume.y:0,true,returning?memory.resume.group:[]);
  }).catch(()=>status('选读索引暂时不可用。'+button("retry","重试")+'　<a href="./">返回首页</a>'));
})();
