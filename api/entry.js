// Keep the last self-contained reader available if the upstream HTML is unreachable.
module.exports = async function entry(req, res) {
  const id = req.query.__article;
  if (id !== undefined && (typeof id !== "string" || !/^[a-z0-9-]{1,300}$/.test(id))) {
    res.status(400).end();
    return;
  }
  const path = id ? "articles/" + id + "/" : "";
  const url = "https://zwphhxx.github.io/global-news-digest/" + path + "index.html";
  res.setHeader("Cache-Control", "private, no-store");
  try {
    const rsp = await fetch(url, {redirect:"error", signal:AbortSignal.timeout(5500)});
    if (rsp.status === 404 && id) {
      res.status(404).end("Not found");
      return;
    }
    if (!rsp.ok) throw new Error("Unavailable");
    const body = await rsp.text();
    if (!body.includes('id="app"') || !body.includes("data-content-indexes")) throw new Error("Invalid HTML");
    res.setHeader("Content-Type", "text/html; charset=utf-8");
    res.status(200).end(body);
  } catch {
    const params = new URLSearchParams(req.url.split("?")[1] || "");
    params.delete("__article");
    const query = params.toString();
    res.setHeader("Location", "/standby/" + path + (query ? "?" + query : ""));
    res.status(307).end();
  }
};
