const assert = require("node:assert/strict");
const entry = require("../api/entry.js");
async function read(id, fetch) {
  global.fetch=fetch;
  const res={headers:{}, setHeader(k,v){this.headers[k]=v},status(code){this.code=code;return this},end(body){this.body=body}};
  await entry({query:{__article:id},url:"/api/entry?view=voices"},res);
  return res;
}
(async()=>{
  const offline=async()=>{throw Error("offline")};
  const page=await read(undefined,offline);
  assert.equal(page.code,307);
  assert.equal(page.headers.Location,"/standby/?view=voices");
  const story=await read("news--test",offline);
  assert.equal(story.headers.Location,"/standby/articles/news--test/?view=voices");
  assert.equal((await read("../x",offline)).code,400);
  const html='<main id="app"></main><script data-content-indexes></script>';
  assert.equal((await read(undefined, async()=>({ok:true,text:async()=>html}))).body,html);
  assert.equal((await read("news--test",async()=>({status:404}))).code,404);
  console.log("Verified live, outage, missing article and invalid paths");
})().catch(e=>{console.error(e);process.exitCode=1});
