const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const testEvents = {};
const nav = new Map();
const app = {innerHTML:'',querySelectorAll:()=>[],addEventListener(type,cb){testEvents[type]=cb;},querySelector:()=>null};
const location = {origin:'https://example.org', search:"?view=daily&day=2026-12-07"};
const history = {state:null, pushState(state,unused,url){this.state=state;location.search=url;}, replaceState(){},back(){}};
const document = {getElementById(id){if(id==='app')return app;if(id==='footer-date')return {};if(!nav.has(id)) nav.set(id,{setAttribute(name,value){this[name]=value;},removeAttribute(name){delete this[name];}});return nav.get(id);},addEventListener(type,cb){testEvents[type]=cb;}};
const window = {addEventListener(){},scrollTo(){}};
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
assert.equal(nav.get('nav-daily')['aria-current'],'page');
testEvents.submit({target:{id:'daily-date'},preventDefault(){}});
assert.equal(location.search,'?view=daily&day=2026-12-08');
assert.match(app.innerHTML,/next专用标题/);
assert.doesNotMatch(app.innerHTML,/old专用标题/);
location.search='?view=daily&day=2026-12-07&issue=latest&story=new';
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/返回每日重大事件/);
assert.match(app.innerHTML,/详细内容/);
location.search='?view=archive';
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/view=daily&amp;day=2026-12-07/);
location.search='?r=24h';
vm.runInContext('startNews(data)',script);
assert.match(app.innerHTML,/新闻列表/);
console.log('Daily dates, topic grouping, sources, detail links, and legacy navigation passed.');

// A direct wire request must work even if the entire editorial archive is offline.
const wireRequests = [];
const wireElements = new Map();
const wireDocument = {
  getElementById(id) {
    if (!wireElements.has(id)) wireElements.set(id, {isConnected:true, setAttribute() {}});
    return wireElements.get(id);
  }
};
const wireContext = vm.createContext({
  ...ctx,
  document: wireDocument,
  location: {origin:location.origin, search:"?view=wire"},
  AbortSignal,
  fetch: async url => {
    wireRequests.push(url);
    if (!url.includes("/headlines/headlines.json")) throw new Error("Archive unavailable");
    return {ok:true, json:async () => ({checkedAt:"2026-12-08T01:30:00Z", items:[
      {title:"Source report", source:"Publisher", publishedAt:"2026-12-08T01:24:00Z", url:"https://example.org/item"}
    ]})};
  }
});
vm.runInContext(fs.readFileSync("frontend/app.js","utf8"), wireContext);
setImmediate(() => {
  assert.equal(wireRequests.length, 1);
  assert.match(wireDocument.getElementById("wire-items").innerHTML, /Source report/);
  console.log("Wire direct entry works independently of the archive.");
});
