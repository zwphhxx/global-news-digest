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
  function renderNext(other=false) {
    const end=$("next");
    if(!end) return;
    const candidates=list(other);
    candidate=candidates[0];
    if(pinned){pinned.remove();pinned=null}
    if(!candidate){end.innerHTML=empty();return}
    const {row,reason}=candidate;
    end.innerHTML='<div class="label">'+esc(reason)+'</div>'+button("next",row.title+" →","next")+
      '<div class="topline"><small>'+tag(row)+'</small>'+(candidates.length>1?button("different","换个话题"):"")+'</div>';
    if(!navigator.connection?.saveData){
      pinned=document.createElement("link");
      pinned.rel="prefetch";pinned.as="fetch";pinned.href=readURL(row.id)+"item.json";
      document.head.append(pinned);
    }
  }
  function figure(item) {
    const pic=item.media?.cover;
    if(!/^\/media\/[0-9a-f]{64}\.(webp|png|jpe?g)$/.test(pic?.url)) return "";
    const label = pic.kind==="editorial-illustration"?"AI 插画":pic.kind?.startsWith("reference")?"资料图":"配图";
    return '<figure><img alt="'+esc(pic.alt || "")+'" src=".'+pic.url+'"><figcaption>'+
      esc(pic.label?.includes(label)?pic.label:label+" · "+(pic.label||pic.alt||item.title))+
      (pic.credit?"　"+link(pic.creditUrl,pic.credit):"")+(pic.license?" · "+link(pic.licenseUrl,pic.license):"")+
      (pic.modifications?" · "+esc(pic.modifications):"")+'</figcaption></figure>';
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
  function cover(item,row,actionText="开始阅读") {
    const fig=figure(item);
    return '<section class="cover'+(fig?'':' plain')+'">'+fig+'<div><div class="label">'+tag(row)+
      '</div><h1>'+esc(row.title)+'</h1><p class="lead">'+esc(item.summary)+'</p><div class="actions">'+
      button("copy",actionText,"primary")+button("skip","换一篇")+'<a href="'+readURL(row.id)+'">完整报道</a></div></div></section>';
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
    return cover(item,row,citation?"查看原文出处":blocks?"开始阅读":notes?"了解背景":"查看来源")+'<article id="body">'+citation+blocks+(notes?'<div class="notes">随文读懂'+notes+'</div>':'')+
      (citation && item.sources.length===1?'':'<details><summary>报道依据与原文</summary><ol>'+sourceList+'</ol></details>')+
      '<div class="actions"><a href="'+readURL(row.id)+'">查看完整报道、图表与修订记录 →</a>'+button("explore","探索其他领域")+
      '</div></article><section id="next" class="reading-end"></section>';
  }
  function nav(type) {
    mode=type;
    for (const b of document.querySelectorAll("nav button"))b.setAttribute("aria-current",String(b.dataset.act===mode));
  }
  function remember() {
    if(!current || mode!=="now" || !$("body") || paused) return;
    memory.resume={id:current.id,y:Math.round(scrollY)};
    save();
    history.replaceState(memory.resume,"");
  }
  async function show(row,restore=0,replace=false) {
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
      prefs.read=[...prefs.read.filter(id=>id!==row.id),row.id].slice(-800);
      prefs.streak=prefs.lastTag===row.tags[0]?prefs.streak+1:1;
      prefs.lastTag=row.tags[0];
      memory.resume={id:row.id,y:restore};
      save();
      const url="./read.html?start="+row.id;
      history[replace?"replaceState":"pushState"](memory.resume,"",url);
      document.title=row.title+" · GND";
      document.querySelectorAll(".cover img").forEach(fitImage);
      const img=stream.querySelector("img");
      if(img){
        const fallback=()=>{img.closest(".cover").classList.add("plain");img.closest("figure").remove()};
        img.onerror=fallback;
        if(img.complete&&!img.naturalWidth){img.onerror=null;fallback()}
      }
      renderNext();
      stream.focus({preventScroll:true});
      window.scrollTo(0,restore);
      if(restore && img) img.addEventListener("load",()=>{if(request===serial && scrollY<=restore)window.scrollTo(0,restore)},{once:true});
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
    const resume=memory.resume && items.get(memory.resume.id);
    const filters=["",...fields()].map(t=>'<button data-act="only:'+esc(t)+'" aria-pressed="'+(prefs.only===t)+'">'+esc(t||"全部")+'</button>').join("");
    stream.innerHTML='<section class="catalog"><div class="topline"><h1>'+(type==="magazine"?"本期选读":"发现新话题")+'</h1>'+
      '<a href="./?search=1">搜索</a></div>'+(resume?button("resume","上次读到　"+resume.title,"label"):"")+
      '<div class="tags">'+filters+'</div><div class="grid">'+options.slice(0,12).map(({row})=>'<button class="story" data-act="open:'+row.id+'">'+
      '<small>'+tag(row)+'</small><strong>'+esc(row.title)+'</strong></button>').join("")+'</div>'+
      (!options.length?'<p>此范围暂无更多未读内容。可选择其他领域或查看<a href="./?view=all&amp;r=24h">全部新闻</a>。</p>':'')+knowledge()+'</section>';
    if(type==="magazine" && options[0]) {
      const first=options[0].row,ver=serial;
      json(readURL(first.id)+"item.json").then(data=>{
        if(ver!==serial || data.item?.contentId!==first.id || data.item.canonicalId ||
          data.item.withdrawn || data.item.windowEnd!==first.time)return;
        const target=stream.querySelector(".grid");
        target.firstElementChild?.remove();
        target.insertAdjacentHTML("beforebegin",cover(data.item,first));
        const hero=stream.querySelector(".cover");
        hero.querySelector('[data-act="copy"]').dataset.act="open:"+first.id;
        hero.querySelector('[data-act="skip"]').remove();
        const img=hero.querySelector("img");
        if(img){fitImage(img);img.onerror=()=>{hero.classList.add("plain");img.closest("figure").remove()};if(img.complete&&!img.naturalWidth){img.onerror();img.onerror=null}}
      }).catch(()=>{});
    }
    window.scrollTo(0,0);
  }
  function action(value) {
    const [key,arg]=value.split(":");
    if(key==="retry"){location.reload();return}
    if(!inventory)return;
    if(key==="options"){fieldsUI();settings.showModal()}
    if(key==="clear"){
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
      else show(last||list(false,null)[0]?.row,last?memory.resume.y:0);
    }
    if(key==="different"&&candidate){prefs.omit.push(candidate.row.id);renderNext(true)}
    if(key==="skip")show(list(true)[0]?.row);
    if(key==="copy")$("body")?.scrollIntoView();
    if(key==="next"&&candidate) {
      if(prefs.personal&&current)prefs.recent=[...current.tags,...prefs.recent].slice(0,6);
      show(candidate.row);
    }
  }
  // A deliberate second upward swipe at the end can advance, never scroll-jump on its own.
  let swipe=null,scrollTimer;
  window.addEventListener("scroll",()=>{
    clearTimeout(scrollTimer);
    scrollTimer=setTimeout(remember,240);
  },{passive:true});
  document.addEventListener("touchstart",e=>{
    swipe=null;
    if(e.touches.length!==1||!current||!candidate||settings.open||e.target.closest("a,button,input,summary"))return;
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
  $("personal").onchange=e=>{prefs.personal=e.target.checked;save()};
  settings.onclose=()=>mode==="now"?renderNext():catalog(mode);
  window.addEventListener("pagehide",remember);
  window.addEventListener("popstate",e=>{
    clearTimeout(scrollTimer);
    current=null;
    show(items.get(e.state?.id || new URLSearchParams(location.search).get("start")),e.state?.y||0,true);
  });
  history.scrollRestoration="manual";
  json("./reading-supply.json").then(data=>{
    if(data.schema!==1||!data.items.every(r=>valid(r.id)))throw Error("index");
    inventory=data;items=new Map(data.items.map(i=>[i.id,i]));
    const query=new URLSearchParams(location.search), start=query.get("start"),after=query.get("after");
    const last=items.get(memory.resume?.id);
    if(after)prefs.read.push(after);
    const first=after?list(false,items.get(after)||null)[0]?.row:
      items.get(start)||last||items.get(data.lead)||list()[0]?.row;
    if(start&&!items.has(start))timed("该篇未在近期选读中，已切换到可读内容");
    show(first,first&&first===last&&!after?memory.resume.y:0,true);
  }).catch(()=>status('选读索引暂时不可用。'+button("retry","重试")+'　<a href="./">返回首页</a>'));
})();
