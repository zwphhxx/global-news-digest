const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const source = fs.readFileSync("frontend/app.js","utf8").split("const searchCriteria")[0];
const base = "https://zwphhxx.github.io/global-news-media";
const path = "/media/" + "a".repeat(64) + ".webp";
const ctx = vm.createContext({URL,document:{baseURI:"https://example.org/site/"},location:{origin:"https://example.org"}});
const cfg = {base, allow:true, paths:[path.slice(1)]};
vm.runInContext(source.replace("const imageRoute = null;", "const imageRoute = "+JSON.stringify(cfg)+";"),ctx);
assert.equal(ctx.routedImage(path),base+path);
assert.equal(ctx.routedImage(path.replace("aaaa","bbbb")),"");
assert.equal(ctx.routedImage("/media/../bad"),"");
let stopped=false;
const img={src:base+path,dataset:{},removeAttribute(k){assert.equal(k,"srcset")}};
const event={target:img,stopImmediatePropagation(){stopped=true}};
assert.equal(ctx.retryOriginal(event),true);
assert.equal(img.src,"https://example.org/site"+path);
assert.ok(stopped);
assert.equal(ctx.retryOriginal(event),false);
console.log("Verified image routing and one-shot local fallback");
const proxy = "https://global-news-vercel.vercel.app", reader = "https://zwphhxx.github.io/global-news-digest";
for (const origin of [proxy, "https://zwphhxx.github.io"]) {
  const site = vm.createContext({URL,document:{baseURI:origin+"/"},location:{origin}});
  const config = {...cfg,proxy,reader};
  vm.runInContext(source.replace("const imageRoute = null;", "const imageRoute = "+JSON.stringify(config)+";"),site);
  const fresh = path.replace("aaaa","bbbb");
  assert.equal(site.routedImage(path),(origin===proxy?proxy:base)+path);
  assert.equal(site.routedImage(fresh),(origin===proxy?proxy+"/pending":reader)+fresh);
  for (const key of [path,fresh]) {
    const target={src:site.routedImage(key),dataset:{},removeAttribute(){}};
    assert.ok(site.retryOriginal({target,stopImmediatePropagation(){}}));
    assert.equal(target.src,(origin===proxy && key===path?base:proxy)+key);
    assert.equal(site.retryOriginal({target}),false);
  }
}

const primary = "https://photos.example.org";
const thumb = "/media/thumbs/" + "a".repeat(64) + "-320.webp";
const pending = path.replace("aaaa", "cccc");
for (const preferBackup of [false, true]) {
  const config = {base:primary, fallback:base, direct:true, preferBackup, proxy, reader,
    allow:false, paths:[pending.slice(1)], exceptions:[(preferBackup ? thumb : path).slice(1)]};
  const site = vm.createContext({URL,document:{},location:{origin:proxy}});
  vm.runInContext(source.replace("const imageRoute = null;", "const imageRoute = "+JSON.stringify(config)+";"),site);
  assert.equal(site.routedImage(path),base+path);
  assert.equal(site.routedImage(thumb),primary+thumb);
  assert.equal(site.routedImage(pending),reader+pending);
  const target = {src:base+path, currentSrc:primary+thumb, dataset:{}, removeAttribute(k){assert.equal(k,"srcset")}};
  assert.ok(site.retryOriginal({target,stopImmediatePropagation(){}}));
  assert.equal(target.src,base+thumb);
  assert.equal(site.retryOriginal({target}),false);
  const early = {complete:true, naturalWidth:0, src:primary+thumb, dataset:{}, removeAttribute(){}};
  site.watchImages({querySelectorAll(){return [early]}});
  assert.equal(early.src,base+thumb);
  assert.equal(site.retryOriginal({target:{src:base+path,dataset:{}}}),false);
}
console.log("R2 fallback verified for responsive images and pre-rendered covers");
