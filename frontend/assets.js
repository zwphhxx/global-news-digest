const marketGroups = [
  {label:"亚欧股指", symbols:["SSE:000300", "SSE:000001", "HSI:HSI", "INDEX:NKY", "XETR:DAX"]},
  {label:"美股指数差价合约", symbols:["FOREXCOM:SPXUSD", "FOREXCOM:NSXUSD", "FOREXCOM:DJI"]},
  {label:"外汇", symbols:["FX_IDC:USDCNH", "FX:USDJPY", "FX:EURUSD", "FX:GBPUSD"]},
  {label:"原油", symbols:["TVC:UKOIL", "TVC:USOIL"]},
  {label:"美国国债收益率（%，日度）", symbols:["FRED:DGS2", "FRED:DGS10", "FRED:DGS30"]}
];

const spotAssets = [
  {name:"黄金", code:"XAU", unit:"美元／金衡盎司", source:"Gold API", url:"https://gold-api.com/assets/gold"},
  {name:"白银", code:"XAG", unit:"美元／金衡盎司", source:"Gold API", url:"https://gold-api.com/assets/silver"},
  {name:"比特币", code:"BTC", unit:"美元／枚", source:"Coinbase", url:"https://exchange.coinbase.com/trade/BTC-USD"},
  {name:"以太坊", code:"ETH", unit:"美元／枚", source:"Coinbase", url:"https://exchange.coinbase.com/trade/ETH-USD"}
];
const quoteTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone:"Asia/Shanghai", year:"numeric", month:"2-digit", day:"2-digit",
  hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23"
});
const quotePrice = new Intl.NumberFormat("zh-CN", {minimumFractionDigits:2, maximumFractionDigits:3});

async function readSpot(asset) {
  const metal = asset.source === "Gold API";
  const url = metal ? `https://api.gold-api.com/price/${asset.code}`
    : `https://api.exchange.coinbase.com/products/${asset.code}-USD/ticker`;
  const response = await fetch(url, {cache:"no-store", credentials:"omit", signal:AbortSignal.timeout(10000)});
  if (!response.ok) throw new Error("报价暂不可用");
  const data = await response.json();
  const price = Number(data.price);
  const time = Date.parse(metal ? data.updatedAt : data.time);
  if (!(Number.isFinite(price) && price > 0 && Number.isFinite(time)) ||
      (metal && (data.symbol !== asset.code || (data.currency && data.currency !== "USD")))) {
    throw new Error("报价字段无效");
  }
  return {price, time};
}

export function startAssetBoard(app) {
  app.innerHTML = `<header class="section-head"><h1>重要资产价格</h1></header>
    <section class="spot-section" aria-labelledby="spot-heading">
      <div class="market-heading"><h2 id="spot-heading">贵金属与加密资产</h2><span>每 30 秒查询 · 北京时间</span></div>
      <div class="spot-quotes">${spotAssets.map(a => `<article class="spot-quote">
        <header><h3>${a.name}</h3><small>${a.code}</small></header>
        <strong class="spot-price">—</strong><span>${a.unit}</span>
        <div class="spot-source"><a href="${a.url}" target="_blank" rel="noopener noreferrer">${a.source}</a> <time></time></div>
        <small class="quote-state">读取中</small></article>`).join("")}</div>
    </section>
    <section aria-labelledby="world-heading" class="world-markets">
      <div class="market-heading"><h2 id="world-heading">全球市场</h2><a href="https://www.tradingview.com/markets/" target="_blank" rel="noopener noreferrer">TradingView 行情原页</a></div>
      <p class="market-note">美股三项为 FOREX.com 的股指差价合约。美债为 2 年、10 年和 30 年期日度收益率。行情随来源更新，E 表示日终，D 表示延时。</p>
      <div class="market-board"><p class="widget-status" role="status">正在连接市场行情…</p></div>
    </section>`;

  const board = app.querySelector(".market-board");
  const status = board.querySelector(".widget-status");
  const widget = document.createElement("tv-market-data");
  widget.setAttribute("symbol-sectors", JSON.stringify(marketGroups.map(g => ({sectionName:g.label, symbols:g.symbols}))));
  board.append(widget);
  // The provider draws and updates quotes in its own component, independently of news editions.
  const unavailable = () => {
    status.hidden = false;
    status.textContent = "行情组件暂时无法连接，可打开 TradingView 行情原页。";
    widget.hidden = true;
  };
  const timeout = setTimeout(unavailable, 20000);
  import("https://widgets.tradingview-widget.com/w/zh_CN/tv-market-data.js")
    .then(() => customElements.whenDefined("tv-market-data"))
    .then(() => { clearTimeout(timeout); widget.hidden = false; status.hidden = true; })
    .catch(() => { clearTimeout(timeout); unavailable(); });

  const rows = [...app.querySelectorAll(".spot-quote")];
  const latest = new Map();
  let loading = false;
  async function refresh() {
    if (loading || document.hidden) return;
    loading = true;
    await Promise.all(spotAssets.map(async (asset, index) => {
      const row = rows[index];
      const state = row.querySelector(".quote-state");
      try {
        const next = await readSpot(asset);
        if (!latest.has(asset.code) || next.time >= latest.get(asset.code).time) latest.set(asset.code, next);
        const {price, time} = latest.get(asset.code);
        row.querySelector(".spot-price").textContent = quotePrice.format(price);
        const stamp = row.querySelector("time");
        stamp.dateTime = new Date(time).toISOString();
        stamp.textContent = quoteTime.format(time);
        state.textContent = Date.now() - time > 5 * 60000 ? "最近可得报价" : "";
      } catch {
        state.textContent = latest.has(asset.code) ? "更新失败，保留上次报价" : "暂未取得报价";
      }
    }));
    loading = false;
  }
  refresh();
  const timer = setInterval(refresh, 30000);
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("pagehide", event => {
    if (!event.persisted) {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    }
  });
}
