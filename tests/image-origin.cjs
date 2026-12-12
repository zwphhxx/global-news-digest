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
