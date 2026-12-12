/* Offline integration with the production reader's JSON files and route handlers. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const root = process.argv[2] || "reader-dist";
const json = file => JSON.parse(fs.readFileSync(root + "/" + file));
const home = json("home-index.json");
const requests = [], memory = new Map();
const localStorage = {getItem:key=>memory.get(key)??null,setItem:(key,val)=>memory.set(key,val),removeItem:key=>memory.delete(key)};
const app = {innerHTML:"",dataset:{},addEventListener(){},querySelectorAll:()=>[],querySelector:()=>null};
const document = {baseURI:"https://reader.example/",getElementById:id=>id==="app"?app:null,addEventListener(){},querySelector:()=>null};
const ctx = vm.createContext({URL, URLSearchParams, Intl, localStorage, document, history:{}, location:{origin:"https://reader.example",search:""},
  window:{setInterval(){},addEventListener(){}}, fetch: async path => {
    const file = path.replace(/^\.\//,"");
    requests.push(file);
    return {ok:true,json:async()=>json(file)};
  }});
const source = fs.readFileSync(root+"/app.js","utf8");
const harness = source.slice(0,source.lastIndexOf("if (document.querySelector?.(\".masthead\")"))
  .replace("  render({restore: true});\n}", `  return {loadUnifiedSearch, groupedResults, renderTimeline, saveFollow, checkpoint,
    startHome:data=>{homeIndex=data;renderIndexedHome(new URLSearchParams())}};
}`);
vm.runInContext(harness,ctx);
const api = vm.runInContext('startNews({editions:[]},null,true)',ctx);
(async()=>{
  const days = json("archive/index.json").days;
  const collected = days.flatMap(day=>day.editions.map(e=>e.id));
  assert.deepEqual(collected.sort(),json("news-data.json").editions.map(e=>e.id).sort());
  const calendar = await vm.runInContext('loadCalendarRoute(new URLSearchParams("view=archive"))',ctx);
  assert.equal(calendar.calendar.length, days.length);
  assert.deepEqual(requests, ["archive/index.json"]);
  const day = days.at(-1);
  ctx.issue = day.editions[0].id;
  const edition = await vm.runInContext('loadCalendarRoute(new URLSearchParams({edition:issue}))',ctx);
  assert.equal(edition.day, day.day);
  assert.ok(edition.editions.some(e=>e.id===ctx.issue));
  assert.equal(requests.length, 3);
  assert.ok(!requests.includes("news-data.json"));
  requests.length=0;
  api.startHome(home);
  assert.ok(app.innerHTML.includes("homepage-reports"));
  const parts = json("search-index.json").parts;
  const date = parts[0].last;
  const narrow = new URLSearchParams({search:"1",from:date,to:date});
  const found = await api.loadUnifiedSearch(narrow);
  assert.ok(api.groupedResults(found.items,narrow).length);
  assert.equal(requests.length-1, parts.filter(p=>p.first<=date&&p.last>=date).length);
  assert.ok(!requests.includes("news-data.json"));
  const all = await api.loadUnifiedSearch(new URLSearchParams({q:"market"}));
  assert.deepEqual(all.items.map(i=>i.contentId).sort().join(","),["news","voice","company"]
    .flatMap(k=>json("search-"+k+".json").items.map(i=>i.contentId)).sort().join(","));
  const row = json("tracking.json").topics.find(t=>t.count>1);
  const data = json(row.path);
  const before = {...data.topic, version:"old"};
  api.saveFollow(before,true);
  api.checkpoint(before,data.nodes.slice(1));
  api.renderTimeline(data);
  assert.match(app.innerHTML,/上次阅读后新增 1 条进展/);
  api.renderTimeline(data);
  assert.doesNotMatch(app.innerHTML,/上次阅读后新增/);
  assert.equal(api.saveFollow(data.topic,false),true);
  console.log("Home, date partitions, full coverage and read checkpoints passed",all.items.length);
})().catch(e=>{console.error(e);process.exitCode=1});
