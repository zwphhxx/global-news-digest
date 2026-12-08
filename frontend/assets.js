const marketGroups = [
  {label:"亚欧股指", instruments:[
    ["SSE:000300", "沪深 300 指数"], ["SSE:000001", "上证综合指数"],
    ["HSI:HSI", "恒生指数"], ["INDEX:NKY", "日本 225 指数"], ["XETR:DAX", "德国 DAX 指数"]
  ]},
  {label:"美股指数差价合约", instruments:[
    ["FOREXCOM:SPXUSD", "美国标普 500 差价合约"], ["FOREXCOM:NSXUSD", "美国科技 100 差价合约"],
    ["FOREXCOM:DJI", "美国华尔街 30 差价合约"]
  ]},
  {label:"外汇", instruments:[
    ["FX_IDC:USDCNH", "美元兑离岸人民币"], ["FX:USDJPY", "美元兑日元"],
    ["FX:EURUSD", "欧元兑美元"], ["FX:GBPUSD", "英镑兑美元"]
  ]},
  {label:"原油", instruments:[["TVC:UKOIL", "布伦特原油"], ["TVC:USOIL", "WTI 原油"]]},
  {label:"美国国债收益率（%，日度）", instruments:[
    ["FRED:DGS2", "美国 2 年期国债收益率"], ["FRED:DGS10", "美国 10 年期国债收益率"],
    ["FRED:DGS30", "美国 30 年期国债收益率"]
  ]}
];

const spotAssets = [
  {name:"黄金", code:"XAU", unit:"美元／金衡盎司", source:"Data by Standard Bullion", url:"https://standardbullion.com/spot-gold-price", baseline:"较日内开盘"},
  {name:"白银", code:"XAG", unit:"美元／金衡盎司", source:"Data by Standard Bullion", url:"https://standardbullion.com/spot-silver-price", baseline:"较日内开盘"},
  {name:"比特币", code:"BTC", symbol:"COINBASE:BTCUSD", unit:"美元／枚", source:"Coinbase", baseline:"近 24 小时", url:"https://exchange.coinbase.com/trade/BTC-USD", history:"https://www.tradingview.com/symbols/BTCUSD/?exchange=COINBASE"},
  {name:"以太坊", code:"ETH", symbol:"COINBASE:ETHUSD", unit:"美元／枚", source:"Coinbase", baseline:"近 24 小时", url:"https://exchange.coinbase.com/trade/ETH-USD", history:"https://www.tradingview.com/symbols/ETHUSD/?exchange=COINBASE"}
];
const quoteTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone:"Asia/Shanghai", year:"numeric", month:"2-digit", day:"2-digit",
  hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23"
});
const quotePrice = new Intl.NumberFormat("zh-CN", {minimumFractionDigits:2, maximumFractionDigits:3});

const changeAmount = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits:2, maximumFractionDigits:3, signDisplay:"exceptZero"
});
const changePercent = new Intl.NumberFormat("zh-CN", {
  style:"percent", minimumFractionDigits:2, maximumFractionDigits:2, signDisplay:"exceptZero"
});

async function getQuoteJson(url) {
  const response = await fetch(url, {cache:"no-store", credentials:"omit", signal:AbortSignal.timeout(10000)});
  if (!response.ok) throw new Error("报价暂不可用");
  return response.json();
}

function spotQuote(price, time, baseline) {
  if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(time)) throw new Error("报价字段无效");
  const change = Number.isFinite(baseline) && baseline > 0 ? price - baseline : null;
  return {price, time, change, ratio:change === null ? null : change / baseline};
}

async function readCoinbase(asset) {
  const url = `https://api.exchange.coinbase.com/products/${asset.code}-USD`;
  const [ticker, stats] = await Promise.all([
    getQuoteJson(`${url}/ticker`),
    getQuoteJson(`${url}/stats`).catch(() => null)
  ]);
  return spotQuote(Number(ticker.price), Date.parse(ticker.time), Number(stats?.open));
}

async function readBullion(asset, feed) {
  const quotes = await feed;
  const metal = quotes.metals?.find(quote => quote.symbol === asset.code);
  if (quotes.unit !== "USD per troy ounce") throw new Error("报价单位无效");
  return spotQuote(metal?.ask, Date.parse(quotes.updated), metal?.open);
}

const indexHistory = new Set(marketGroups[0].instruments.map(([symbol]) => symbol));
function historySource(symbol) {
  if (indexHistory.has(symbol)) return `https://www.tradingview.com/symbols/${symbol.replace(":", "-")}/`;
  if (symbol.startsWith("FRED:")) return `https://fred.stlouisfed.org/series/${symbol.slice(5)}`;
  return "";
}
const assetPath = symbol => historySource(symbol) || `./?view=assets&symbol=${encodeURIComponent(symbol)}`;
const chartAssets = new Map(marketGroups.flatMap(({label, instruments}) =>
  instruments.map(([symbol, name]) => [symbol, {name, label}])
));

function showChart(app, symbol) {
  const spot = spotAssets.find(asset => asset.symbol === symbol);
  if (spot) {
    location.replace(spot.history);
    return;
  }
  const asset = chartAssets.get(symbol);
  const back = '<a class="back" href="./?view=assets">返回资产面板</a>';
  if (!asset) {
    app.innerHTML = `<header class="section-head">${back}<h1>未收录此资产</h1></header>`;
    return;
  }
  const external = historySource(symbol);
  if (external) {
    location.replace(external);
    return;
  }
  const fullChart = `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(symbol)}`;
  const ranges = [["1D", "分时"], ["1M", "近一月"], ["6M", "近半年"], ["1Y", "近一年"], ["ALL", "全部"]];
  const initial = "1M";
  document.title = `${asset.name}走势 · 全球新闻动态`;
  app.innerHTML = `<header class="section-head">${back}<h1>${asset.name}</h1>
    <p class="range-caption">${asset.label} · ${symbol}</p></header>
    <section class="world-markets" aria-labelledby="chart-heading">
      <div class="market-heading"><h2 id="chart-heading">价格走势</h2>
        <a href="${fullChart}" target="_blank" rel="noopener noreferrer">查看完整行情</a></div>
      <div class="range-links chart-ranges" role="group" aria-label="走势区间">${ranges.map(([value, text]) =>
        `<button type="button" data-period="${value}" aria-pressed="${value === initial}">${text}</button>`).join("")}</div>
      <p class="widget-status" role="status">正在读取走势…</p>
      <tv-mini-chart symbol="${symbol}" time-frame="${initial}" show-time-scale></tv-mini-chart>
    </section>`;
  const chart = app.querySelector("tv-mini-chart");
  const buttons = app.querySelectorAll("[data-period]");
  for (const button of buttons) {
    button.addEventListener("click", () => {
      chart.setAttribute("time-frame", button.dataset.period);
      for (const item of buttons) item.setAttribute("aria-pressed", String(item === button));
    });
  }
  const status = app.querySelector(".widget-status");
  const slow = setTimeout(() => { status.textContent = "走势图载入较慢，可打开完整行情。"; }, 12000);
  import("https://widgets.tradingview-widget.com/w/zh_CN/tv-mini-chart.js")
    .then(() => customElements.whenDefined("tv-mini-chart"))
    .then(() => { status.hidden = true; })
    .catch(() => {
      chart.hidden = true;
      status.textContent = "走势图暂时无法载入，可打开完整行情。";
      for (const button of buttons) button.disabled = true;
    }).finally(() => clearTimeout(slow));
}

export function startAssetBoard(app) {
  const symbol = new URLSearchParams(location.search).get("symbol");
  if (symbol !== null) return showChart(app, symbol);
  app.innerHTML = `<header class="section-head"><h1>重要资产价格</h1></header>
    <section class="spot-section" aria-labelledby="spot-heading">
      <div class="market-heading"><h2 id="spot-heading">贵金属与加密资产</h2><span>每 30 秒查询 · 北京时间</span></div>
      <div class="spot-quotes">${spotAssets.map(a => `<article class="spot-quote">
        <a class="spot-detail" href="${a.history || a.url}" aria-label="查看${a.name}走势">
        <header><h3>${a.name}</h3><small>${a.code}</small></header>
        <strong class="spot-price">—</strong><span>${a.unit}${a.symbol ? "" : " · 经销商卖价"}</span></a>
        <div class="spot-change"><span class="change-basis">${a.baseline}</span>
          <strong class="change-values">—</strong></div>
        <div class="spot-source"><a href="${a.url}" target="_blank" rel="noopener noreferrer">${a.source}</a> <time></time></div>
        <small class="quote-state">读取中</small></article>`).join("")}</div>
    </section>
    <section aria-labelledby="world-heading" class="world-markets">
      <div class="market-heading"><h2 id="world-heading">全球市场</h2><a href="https://www.tradingview.com/markets/" target="_blank" rel="noopener noreferrer">TradingView 行情原页</a></div>
      <p class="market-note">美股三项为 FOREX.com 的股指差价合约。美债为 2 年、10 年和 30 年期日度收益率。行情随来源更新，E 表示日终，D 表示延时。</p>
      <label class="market-jump">查看品种走势 <select aria-label="选择行情品种">
        <option value="">选择品种</option>${marketGroups.map(g => `<optgroup label="${g.label}">${g.instruments.map(([code, name]) =>
          `<option value="${code}">${name}</option>`).join("")}</optgroup>`).join("")}</select></label>
      <div class="market-board"><p class="widget-status" role="status">正在连接市场行情…</p></div>
    </section>`;

  app.querySelector(".market-jump select").addEventListener("change", event => {
    if (chartAssets.has(event.target.value)) location.assign(assetPath(event.target.value));
    event.target.selectedIndex = 0;
  });
  const board = app.querySelector(".market-board");
  const status = board.querySelector(".widget-status");
  const widget = document.createElement("tv-market-data");
  widget.setAttribute("symbol-sectors", JSON.stringify(marketGroups.map(g => ({sectionName:g.label, symbols:g.instruments.map(([symbol]) => symbol)}))));
  const template = new URL("./?view=assets", location.href).href + "&symbol={tvprosymbol}";
  widget.setAttribute("symbol-url", template);
  widget.addEventListener("tv-link-open", event => {
    const symbol = event.detail?.context?.symbol;
    if (!chartAssets.has(symbol)) return;
    event.preventDefault();
    location.assign(assetPath(symbol));
  });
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
    const bullion = getQuoteJson("https://standardbullion.com/spot-prices.json");
    await Promise.all(spotAssets.map(async (asset, index) => {
      const row = rows[index];
      const state = row.querySelector(".quote-state");
      try {
        const next = await (asset.symbol ? readCoinbase(asset) : readBullion(asset, bullion));
        if (!latest.has(asset.code) || next.time >= latest.get(asset.code).time) latest.set(asset.code, next);
        const {price, time, change, ratio} = latest.get(asset.code);
        row.querySelector(".spot-price").textContent = quotePrice.format(price);
        const values = row.querySelector(".change-values");
        values.textContent = change === null ? "涨跌暂不可用" : `${changePercent.format(ratio)}（${changeAmount.format(change)}）`;
        values.dataset.direction = change > 0 ? "up" : change < 0 ? "down" : "flat";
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
