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
  function openMenu(){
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
      .map((s,i)=>i%2?unit(s):segment(s)).join("");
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
    return immersive(data,row,citation?"查看原文出处":blocks?"开始阅读":notes?"了解背景":"查看来源")+'<article id="body" tabindex="-1">'+
      '<div class="topline"><small>'+tag(row)+'</small>'+button("now","返回封面 ↑")+'</div>'+
      '<p class="intro">'+esc(item.summary)+'</p>'+citation+blocks+(notes?'<div class="notes">随文读懂'+notes+'</div>':'')+
      (citation && item.sources.length===1?'':'<details><summary>报道依据与原文</summary><ol>'+sourceList+'</ol></details>')+
      '<div class="actions"><a href="'+readURL(row.id)+'">查看完整报道、图表与修订记录 →</a>'+button("explore","探索其他领域")+
      '</div></article><section id="next" class="reading-end"></section>';
  }
  function nav(type) {
    mode=type;
    document.body.dataset.mode=mode;
    document.body.classList.remove("on-cover","reading");
    pinned?.remove();pinned=null;
    for (const b of document.querySelectorAll("nav button"))b.setAttribute("aria-current",String(b.dataset.act===mode));
  }
  function remember() {
    if(!current || mode!=="now" || !$("body") || paused) return;
    memory.resume={id:current.id,y:Math.round(scrollY),group};
    save();
    history.replaceState(memory.resume,"");
  }
  function headerState(){
    document.body.classList.toggle("on-cover",!!current && scrollY<32);
  }
  async function show(row,restore=0,replace=false,sequence=[]) {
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
      document.body.classList.add("reading");
      syncBookmark();
      group=arr(sequence).filter(id=>items.has(id)).slice(0,groupSize);
      prefs.read=[...prefs.read.filter(id=>id!==row.id),row.id].slice(-800);
      prefs.streak=prefs.lastTag===row.tags[0]?prefs.streak+1:1;
      prefs.lastTag=row.tags[0];
      renderNext();
      memory.resume={id:row.id,y:restore,group};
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
  function catalog(type) {
    remember();serial++;current=null;
    nav(type);
    const options=list(false,null);
    const magazine=type==="magazine";
    document.title=(magazine?"本期选读":"探索")+" · GND";
    if(magazine){
      const withPhoto=options.slice(0,6).findIndex(c=>c.row.photo);
      if(withPhoto>0)options.unshift(...options.splice(withPhoto,1));
    }
    const resume=memory.resume && items.get(memory.resume.id);
    const filters=["",...fields()].map(t=>'<button data-act="only:'+esc(t)+'" aria-pressed="'+(prefs.only===t)+'">'+esc(t||"全部")+'</button>').join("");
    const heading=magazine?'<h1>本期选读 <span>THE EDITION</span></h1><small>'+esc(date(inventory.asOf))+' 更新</small>':
      '<h1>发现新话题</h1><a href="./?search=1">搜索</a>';
    const choices='<div class="tags">'+filters+'</div>';
    stream.innerHTML='<section class="catalog"><div class="topline">'+heading+'</div>'+
      (magazine?'<div id="feature"></div>':"")+
      (resume?button("resume","上次读到　"+resume.title,"label"):"")+choices+
      '<div class="grid">'+options.slice(0,12).map(({row})=>'<button class="story" data-act="open:'+row.id+'">'+
      previewImage(row)+'<small>'+tag(row)+'</small><strong>'+esc(row.title)+'</strong></button>').join("")+'</div>'+
      (!options.length?'<p>此范围暂无更多未读内容。可选择其他领域或查看<a href="./?view=all&amp;r=24h">全部新闻</a>。</p>':'')+knowledge()+'</section>';
    if(type==="magazine" && options[0]) {
      const first=options[0].row,ver=serial;
      json(readURL(first.id)+"item.json").then(data=>{
        if(ver!==serial || data.item?.contentId!==first.id || data.item.canonicalId ||
          data.item.withdrawn || data.item.windowEnd!==first.time)return;
        const target=stream.querySelector(".grid");
        target.firstElementChild?.remove();
        $("feature").innerHTML=magazineCover(data,first);
        const img=$("feature").querySelector("img");
        if(img)fitImage(img);
      }).catch(()=>{});
    }
    window.scrollTo(0,0);
  }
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
    if(key==="only"){prefs.only=arg;prefs.omit=[];catalog(mode)}
    if(key==="explore"||key==="magazine"){prefs.only="";prefs.omit=[];catalog(key)}
    if(key==="open")show(items.get(arg));
    if(key==="now"||key==="resume"){
      const last=items.get(memory.resume?.id);
      if(current)window.scrollTo(0,0);
      else show(last||list(false,null)[0]?.row,last?memory.resume.y:0,false,memory.resume?.group);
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
    if(mode==="now")renderNext();
    else catalog(mode);
  };
  $("photo").onclose=()=>$("credit").replaceChildren();
  window.addEventListener("pagehide",remember);
  window.addEventListener("popstate",e=>{
    clearTimeout(scrollTimer);
    current=null;
    show(items.get(e.state?.id || new URLSearchParams(location.search).get("start")),e.state?.y||0,true,e.state?.group);
  });
  history.scrollRestoration="manual";
  json("./reading-supply.json").then(data=>{
    if(data.schema!==1||!data.items.every(r=>valid(r.id)))throw Error("index");
    inventory=data;items=new Map(data.items.map(i=>[i.id,i]));
    const query=new URLSearchParams(location.search), start=query.get("start"),after=query.get("after");
    const last=items.get(memory.resume?.id);
    if(!start&&!after&&query.get("mode")==="magazine"){catalog("magazine");return}
    if(after)prefs.read.push(after);
    const first=after?list(false,items.get(after)||null)[0]?.row:
      items.get(start)||last||items.get(data.lead)||list()[0]?.row;
    if(start&&!items.has(start))timed("该篇未在近期选读中，已切换到可读内容");
    const returning=first && first===last && !after;
    show(first,returning?memory.resume.y:0,true,returning?memory.resume.group:[]);
  }).catch(()=>status('选读索引暂时不可用。'+button("retry","重试")+'　<a href="./">返回首页</a>'));
})();
