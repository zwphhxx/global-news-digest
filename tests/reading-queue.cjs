const assert = require("node:assert/strict");
const fs = require("node:fs");
const select = require("../frontend/queue.js");
const root=process.argv[2]||"pages-dist";
const data=JSON.parse(fs.readFileSync(root+"/reading-supply.json"));
const ids=new Set(data.items.map(r=>r.id)), keys=new Set();
assert.equal(ids.size,data.items.length);
assert.ok(ids.size>10 && ids.size<=360);
for(const row of data.items){
  const rec=JSON.parse(fs.readFileSync(root+"/articles/"+row.id+"/item.json"));
  assert.equal(rec.item.contentId,row.id);
  assert.equal(rec.schema,"CONTENT_BODY_V1");
  assert.equal(rec.item.windowEnd,row.time);
  for(const k of row.keys){assert(!keys.has(k));keys.add(k)}
  for(const id of row.links) assert(ids.has(id));
  for(const t of row.terms)assert.ok(data.notes[t].url.startsWith("https://"));
}
const prefs={personal:true,read:[],omit:[],recent:[],favorites:["科技"]};
const clock=Date.parse(data.asOf);
let cur=null;
for(let n=0;n<10;n++){
  const q=select(data.items,cur,prefs,clock);
  assert(q.length>0);
  cur=q[0].row;
  assert(!prefs.read.includes(cur.id));
  prefs.read.push(cur.id);
}
prefs.only="科技";
assert(select(data.items,cur,prefs,clock).every(x=>x.row.tags.includes("科技")));
prefs.only="";
prefs.read=[...ids];
assert.deepEqual(select(data.items,cur,prefs,clock),[]);
prefs.read=[];
const twin=["贸易","科技"].map((tag,i)=>({...cur,id:String(i),tags:[tag],level:"B"}));
assert.equal(select(twin,null,prefs,clock)[0].row.id,"1");
prefs.personal=false;
assert.equal(select(twin,null,prefs,clock)[0].row.id,"0");
console.log("Reading inventory validated",ids.size);
