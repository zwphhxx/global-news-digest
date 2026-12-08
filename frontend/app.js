"use strict";
const archiveOrigin = document.documentElement?.dataset.archiveOrigin || "";
const production = archiveOrigin || location.origin;
const dayFormatter = new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit"});
const timeFormatter = new Intl.DateTimeFormat("zh-CN", {timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
const readTime = value => Number.isFinite(Date.parse(value)) ? Date.parse(value) : null;
const dateOf = value => dayFormatter.format(value);
const timeOf = value => timeFormatter.format(value);
const timeText = value => `${dateOf(value).slice(5).replace("-", "/")} ${timeOf(value)}`;
const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[char]);
const safeUrl = (value, allowLocal = false) => {
  if (typeof value !== "string") return "";
  try {
    const url = allowLocal && value.startsWith("/") && !value.startsWith("//") ? new URL(value, production) : new URL(value);
    if (allowLocal && value.startsWith("/") && url.origin === production) return url.href;
    return url.protocol === "https:" ? url.href : "";
  } catch {
    return "";
  }
};

function themeFor(story) {
  const subject = `${story.title || ""} ${story.channel || ""} ${story.source || ""}`;
  const themes = [
    ["technology", "硅片", /芯片|半导体|人工智能|科技|chip|semiconductor|software|\bAI\b/i],
    ["energy", "输电线路", /能源|原油|石油|核电|电网|oil|energy|power grid/i],
    ["health", "显微镜", /医疗|卫生|疫苗|药物|疫情|病毒|health|vaccine|virus|hospital/i],
    ["environment", "河流", /环境|气候|海温|台风|洪水|climate|weather|storm|flood/i],
    ["science", "望远镜", /航天|火星|月球|科学|NASA|space|astronom|moon/i],
    ["industry", "厂房", /制造|汽车|工厂|电池|产业链|factory|plant|industrial/i],
    ["economy", "贸易港口", /金融|经济|央行|联储|通胀|贸易|GDP|出口|market|econom|trade|federal reserve|rate cut/i],
    ["diplomacy", "会议桌", /外交|谈判|峰会|条约|联合国|总统|diploma|summit|treaty|minister/i]
  ];
  const [name, label] = themes.find(([, , pattern]) => pattern.test(subject)) || ["society", "城市街景"];
  return {path:`./art/${name}.webp`, caption:`主题插画 · ${label}`, label};
}

function illustratedFigure(story, small = false) {
  const art = themeFor(story);
  return `<figure class="${small ? "thumb-frame" : "cover"} theme-art"><img class="${small ? "thumb" : ""}" src="${art.path}" alt="${art.caption}" loading="${small ? "lazy" : "eager"}" decoding="async"><figcaption>${small ? "主题插画" : `${art.caption}，AI 绘制`}</figcaption></figure>`;
}

async function latestWire() {
  const endpoint = "https://raw.githubusercontent.com/zwphhxx/global-news-digest/headlines/headlines.json";
  const response = await fetch(`${endpoint}?window=${Math.floor(Date.now()/300_000)}`, {cache:"no-store", signal:AbortSignal.timeout(15000)});
  if (!response.ok) throw new Error(response.status);
  const data = await response.json();
  if (!Array.isArray(data.items) || readTime(data.checkedAt) === null) throw new Error("Invalid wire");
  return data;
}

function wireRow(item) {
  const url = safeUrl(item.url);
  const time = readTime(item.publishedAt);
  if (!url || time === null || !item.title) return "";
  const report = item.report?.issue && item.report?.story;
  const photo = photoPriority(item.photo) && safeUrl(item.photo.url, true);
  const art = themeFor(item);
  const visual = photo ? `<figure class="thumb-frame"><img class="thumb" data-theme="${art.path}" data-theme-caption="${art.caption}" src="${esc(photo)}" alt="${esc(item.photo.alt || item.photo.label || "新闻配图")}" loading="lazy"><figcaption>${photoPriority(item.photo) === 2 ? "现场照片" : "资料图"}</figcaption></figure>` : illustratedFigure(item, true);
  const related = report ? `<a class="related-report" href="?${esc(new URLSearchParams({view:"wire", issue:item.report.issue, story:item.report.story}).toString())}">阅读本站报道</a>` : "";
  return `<li class="wire-row"><time datetime="${esc(item.publishedAt)}">${timeText(time)}</time><article><div class="desk">${esc(item.source)}</div><h2><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a></h2>${related}</article>${visual}</li>`;
}

function watchImages(app) {
  app.addEventListener?.("error", event => {
    const img = event.target;
    if (img.tagName !== "IMG") return;
    const frame = img.closest("figure");
    if (!frame) return;
    if (!img.dataset.theme) {
      frame.setAttribute("data-empty-image", "");
      return;
    }
    img.alt = img.dataset.themeCaption;
    frame.querySelector("figcaption").textContent = frame.classList.contains("thumb-frame") ? "主题插画" : img.alt + "，AI 绘制";
    frame.classList.add("theme-art");
    img.src = img.dataset.theme;
    delete img.dataset.theme;
  }, true);
}

function startWire() {
  const app = document.getElementById("app");
  let wireViewState;
  const wireVersion = item => JSON.stringify([item.title, item.report?.issue, item.report?.story, item.photo?.url]);
  function showWire(state, data) {
    state.items.innerHTML = data.items.map(wireRow).join("");
    state.displayed = new Map(data.items.map(item => [item.url, wireVersion(item)]));
    state.button.hidden = true;
  }
  async function checkWire() {
    const state = wireViewState;
    if (!state || state.loading || !state.items.isConnected) return;
    state.loading = true;
    try {
      const data = await latestWire();
      if (!state.items.isConnected) return;
      state.status.textContent = `最近检查 ${timeText(readTime(data.checkedAt))}（北京时间）${data.unavailable?.length ? " · 部分来源暂未更新" : ""}`;
      if (!state.displayed) showWire(state, data);
      else {
        const added = data.items.filter(item => state.displayed.get(item.url) !== wireVersion(item)).length;
        state.button.hidden = !added;
        if (added) {
          state.button.textContent = `查看 ${added} 条更新`;
          state.button.onclick = () => { showWire(state, data); state.items.scrollIntoView({block:"start"}); };
        }
      }
    } catch {
      state.status.textContent = state.displayed ? "暂时无法更新，仍可阅读已载入的快讯" : "快讯暂时无法读取，稍后自动重试";
    } finally {
      state.loading = false;
    }
  }
  function renderWire() {
    app.innerHTML = '<header class="section-head"><h1>快讯</h1><p class="range-caption" id="wire-status" role="status">正在读取…</p></header><button class="wire-updates" id="wire-updates" hidden></button><ul class="news-list wire-list" id="wire-items"></ul>';
    wireViewState = {items:document.getElementById("wire-items"), button:document.getElementById("wire-updates"), status:document.getElementById("wire-status")};
    checkWire();
  }
  if (typeof window.setInterval === "function") {
    const refresh = () => { if (!document.hidden) checkWire(); };
    window.setInterval(refresh, 300_000);
    document.addEventListener("visibilitychange", refresh);
  }
  document.getElementById("nav-wire").setAttribute("aria-current", "page");
  document.title = "快讯 · 全球新闻动态";
  renderWire();
}

function startNews(archive) {
  const editions = archive.editions;
  const app = document.getElementById("app");
  const rankOrder = ["S", "A", "B", "C"];
  const rangeNames = new Map([["24h", "过去 24 小时"], ["today", "今天"], ["yesterday", "昨天"], ["3d", "近 3 天"]]);
  const dayMs = 86_400_000;
  const dayText = value => value.replace(/^(\d{4})-(\d{2})-(\d{2})$/, (_, year, month, day) => `${year}年${Number(month)}月${Number(day)}日`);
  const asArray = value => Array.isArray(value) ? value : [];
  const topicId = story => typeof story.topic === "string" ? story.topic : story.topic?.id;
  const topicLabel = story => story.topic?.label || story.topic?.title || topicId(story);
  const textList = value => Array.isArray(value) ? value.filter(x => typeof x === "string" && x.trim()) : typeof value === "string" && value.trim() ? [value] : [];
  const splitRegions = value => String(value || "").split(/[，、,／/]/).map(part => part.trim()).filter(Boolean);
  const allEntries = editions
    .flatMap(edition => asArray(edition.stories).map((story, index) => ({story, edition, index, time: readTime(edition.publishedAt) ?? readTime(edition.windowEnd)})))
    .filter(entry => entry.time !== null && entry.story.id)
    .sort((first, second) => second.time - first.time || first.index - second.index);
  const currentTime = archive.demo && allEntries.length ? allEntries[0].time : Math.max(Date.now(), allEntries[0]?.time || 0);
  const today = dateOf(currentTime);
  const yesterday = dateOf(currentTime - dayMs);
  const dayBefore = dateOf(currentTime - 2 * dayMs);
  const params = () => new URLSearchParams(location.search);
  const accessKey = entry => JSON.stringify([entry.edition.id, entry.story.id]);
  const seriesFor = id => unique(allEntries.filter(entry => topicId(entry.story) === id));
  const selectDay = value => /^\d{4}-\d{2}-\d{2}$/.test(value || "") && (readTime(value) !== null) && new Date(value).toISOString().slice(0, 10) === value ? value : "";
  const rangeFor = query => rangeNames.has(query.get("r")) ? query.get("r") : query.get("r") === "date" && selectDay(query.get("day")) ? "date" : "24h";
  const href = query => `?${esc(query.toString())}`;
  const rangeUrl = (range, date) => {
    const query = new URLSearchParams({r: range});
    if (range === "date") query.set("day", date);
    return href(query);
  };
  const isSearch = query => query.has("search");
  const isDaily = query => query.get("view") === "daily";
  const dailyQuery = day => new URLSearchParams({view: "daily", day});
  const feedQuery = query => {
    if (query.get("view") === "wire") return new URLSearchParams({view:"wire"});
    if (query.get("view") === "saved") return new URLSearchParams({view:"saved"});
    if (isDaily(query)) return dailyQuery(selectDay(query.get("day")) || defaultDailyDay());
    const copy = new URLSearchParams();
    if (isSearch(query)) copy.set("search", "1");
    for (const name of ["r", "day", "channel", "region", "level", "topic", "edition", "q", "from", "to"]) {
      if (query.get(name)) copy.set(name, query.get(name));
    }
    if (query.has("issue") && (!query.has("story") || !copy.size)) copy.set("edition", query.get("issue"));
    if (!copy.size) copy.set("r", "24h");
    return copy;
  };
  const storyUrl = (entry, context) => {
    const query = feedQuery(context);
    query.set("issue", entry.edition.id);
    query.set("story", entry.story.id);
    return href(query);
  };
  const editionUrl = id => href(new URLSearchParams({edition: id}));
  const topicUrl = id => href(new URLSearchParams({topic: id}));
  function unique(entries) {
    const ids = new Set();
    return entries.filter(({story}) => {
      if (ids.has(story.id)) return false;
      ids.add(story.id);
      return true;
    });
  }
  function scope(query) {
    const topic = query.get("topic");
    const edition = query.get("edition") || (!query.has("story") && query.get("issue"));
    if (topic) return seriesFor(topic);
    if (edition) return unique(allEntries.filter(entry => entry.edition.id === edition));
    if (isSearch(query)) {
      const from = selectDay(query.get("from"));
      const to = selectDay(query.get("to"));
      return unique(allEntries.filter(entry => {
        const date = dateOf(entry.time);
        return (!from || date >= from) && (!to || date <= to);
      }));
    }
    const date = query.get("day");
    const range = rangeFor(query);
    return unique(allEntries.filter(entry => {
      const publishedDay = dateOf(entry.time);
      switch (range) {
        case "today": return publishedDay === today;
        case "yesterday": return publishedDay === yesterday;
        case "3d": return publishedDay >= dayBefore && publishedDay <= today;
        case "date": return publishedDay === date;
        default: return entry.time >= currentTime - dayMs && entry.time <= currentTime;
      }
    }));
  }
  function matching(entries, query) {
    const channel = query.get("channel");
    const region = query.get("region");
    const level = query.get("level");
    const words = (query.get("q") || "").toLowerCase().split(/\s+/u).filter(Boolean);
    return entries.filter(({story}) => {
      if (channel && (story.channel || story.category) !== channel) return false;
      if (region && !splitRegions(story.region).includes(region)) return false;
      if (level && story.level !== level) return false;
      if (!words.length) return true;
      const text = [story.title, story.summary, story.update, story.source, topicLabel(story), ...textList(story.details), ...asArray(story.sections).flatMap(section => section ? [section.title,...textList(section.paragraphs)] : [])].filter(Boolean).join(" ").toLowerCase();
      return words.every(word => text.includes(word));
    });
  }
  function featured(entries, query) {
    if (isSearch(query) || ["topic", "edition", "issue", "channel", "region", "level"].some(key => query.get(key))) return [];
    return [...entries]
      .sort((a, b) => rankOrder.indexOf(a.story.level) - rankOrder.indexOf(b.story.level) || b.time - a.time)
      .filter((entry, index, items) => !topicId(entry.story) || items.findIndex(item => topicId(item.story) === topicId(entry.story)) === index)
      .slice(0, 4);
  }
  function storyMeta({story, time}) {
    const date = /^\d{4}-\d{2}-\d{2}$/.test(story.reported) ? story.reported : "";
    return `<div class="tagline"><span class="desk">${esc(story.channel || story.category)}</span><span>${esc(story.source)}</span><time>${date ? esc(date) : timeText(time) + " 收录"}</time></div>`;
  }
  function mediaCaption(value) {
    if (typeof value !== "string") return "";
    const processingNote = /^(?:等比例缩小|等比缩小|已压缩|压缩后|已转码|WebP\s*(?:压缩|转码)|已裁切|待补图)$/iu;
    return value.split(/\s+·\s+/u).map(part => part.trim()).filter(part => part && !processingNote.test(part)).join(" · ");
  }
  function picture(story, withCredit = false, photo = story.photo, small = false) {
    const url = safeUrl(photo?.url, true);
    const cover = photo === story.photo;
    if (!url || (cover && !photoPriority(photo))) return cover ? illustratedFigure(story, small) : "";
    const caption = mediaCaption(photo.label);
    const source = safeUrl(photo.creditUrl);
    const licenseLink = safeUrl(photo.licenseUrl);
    const ref = (url, name) => url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a>` : esc(name);
    const credit = photo.credit ? ` · ${ref(withCredit ? source : "", photo.credit)}` : "";
    const licence = withCredit && photo.license ? ` · ${ref(licenseLink, photo.license)}` : "";
    const kind = photoPriority(photo) === 2 ? "现场照片" : "资料图";
    const fallback = cover ? ` data-theme="${themeFor(story).path}" data-theme-caption="${themeFor(story).caption}"` : "";
    return `<figure class="${small ? "thumb-frame" : "cover"}"><img class="${small ? "thumb" : ""}" src="${esc(url)}" alt="${esc(mediaCaption(photo.alt) || caption || kind)}"${fallback} loading="${small ? "lazy" : "eager"}" decoding="async"><figcaption>${small ? kind : esc(caption || kind) + credit + licence}</figcaption></figure>`;
  }
  const titledLink = (entry, context) => `<a href="${storyUrl(entry, context)}" data-open-story>${esc(entry.story.title)}</a>`;
  const thumbnail = story => picture(story, false, story.photo, true);
  function highlights(entries, query) {
    const [first, ...others] = entries;
    if (!first) return "";
    const art = others.length ? `<ul class="top-list">${others.map(entry => `<li><article><div>${storyMeta(entry)}<h3>${titledLink(entry, query)}</h3><p>${esc(entry.story.update || entry.story.summary)}</p></div>${thumbnail(entry.story)}</article></li>`).join("")}</ul>` : "";
    return `<section class="highlights" aria-label="头条"><article class="lead">${storyMeta(first)}<h2>${titledLink(first, query)}</h2><p>${esc(first.story.summary)}</p>${picture(first.story)}</article>${art}</section>`;
  }
  function row(entry, query) {
    const {story} = entry;
    return `<li class="news-row"><article>${storyMeta(entry)}<h3>${titledLink(entry, query)}</h3><div class="summary-line"><p class="summary">${esc(story.summary)}</p>${thumbnail(story)}</div>
      </article></li>`;
  }
  function options(label, field, values, query) {
    return `<select aria-label="${label}" name="${field}"><option value="">${label}</option>${values.map(value => `<option value="${esc(value)}"${query.get(field) === value ? " selected" : ""}>${esc(value)}${field === "level" ? " 级" : ""}</option>`).join("")}</select>`;
  }
  function filters(entries, query) {
    const channels = [...new Set(entries.map(({story}) => story.channel || story.category).filter(Boolean))];
    const regions = [...new Set(entries.flatMap(({story}) => splitRegions(story.region)))].sort((a, b) => a.localeCompare(b, "zh"));
    return `<form class="filters" id="filters">${options("全部频道", "channel", channels, query)}${options("全部地区", "region", regions, query)}${options("全部级别", "level", rankOrder, query)}</form>`;
  }
  function rangeBar(query) {
    const range = rangeFor(query);
    return `<div class="range-links">${[...rangeNames].map(([id, label]) => `<a href="${rangeUrl(id)}"${range === id ? ' aria-current="page"' : ""}>${label}</a>`).join("")}
      <form class="date-jump" id="date-jump"><input type="date" aria-label="指定日期（北京时间）" name="day" required value="${esc(range === "date" ? query.get("day") : today)}" max="${today}"><button type="submit">看这一天</button></form></div>`;
  }
  function rangeCaption(query, entries) {
    const date = rangeFor(query) === "today" ? today : rangeFor(query) === "yesterday" ? yesterday : selectDay(query.get("day"));
    const range = rangeFor(query);
    const dateLabel = date ? dayText(date) : range === "3d" ? `${dayText(dayBefore)} 至 ${dayText(today)}` : `${timeText(currentTime - dayMs)} 至 ${timeText(currentTime)}`;
    const issues = new Set(entries.map(entry => entry.edition.id)).size;
    return `${dateLabel} · 北京时间 · ${issues} 期 / ${entries.length} 条`;
  }
  function sideTopics(entries, query) {
    if (query.get("topic") || isSearch(query)) return "";
    const groups = new Map();
    for (const {story} of entries) {
      const id = topicId(story);
      if (id) {
        const info = groups.get(id) || {label: topicLabel(story), count: 0};
        info.count++;
        groups.set(id, info);
      }
    }
    const topics = [...groups].filter(([id, info]) => info.count > 1 || seriesFor(id).length > 1)
      .sort(([, a], [, b]) => b.count - a.count).slice(0, 6);
    if (!topics.length) return "";
    return `<aside class="topic-rail" aria-label="专题与归档"><div class="aside-head"><h2>专题追踪</h2></div><ul class="topic-list">${topics.map(([id, info]) => `<li><a href="${topicUrl(id)}">${esc(info.label)}<span>${seriesFor(id).length} 条进展</span></a></li>`).join("")}</ul>
    <div class="aside-links"><a href="?view=archive">查看按日归档</a><a href="${rangeUrl("date", yesterday)}">回看 ${dayText(yesterday)}</a></div></aside>`;
  }
  function searchForm(query) {
    return `<form class="search-form" id="history-search">
      <input type="search" aria-label="搜索关键词" name="q" placeholder="标题、正文、来源或专题" value="${esc(query.get("q"))}">
      <input type="date" aria-label="开始日期（北京时间）" name="from" value="${selectDay(query.get("from"))}" max="${today}">
      <input type="date" aria-label="结束日期（北京时间）" name="to" value="${selectDay(query.get("to"))}" max="${today}">
      <button type="submit">搜索</button>
    </form>`;
  }
  function renderFeed(query) {
    const entries = scope(query);
    const emptySearch = isSearch(query) && !["q","from","to","region","level","channel"].some(key => query.get(key));
    const entriesShown = emptySearch ? [] : matching(entries, query);
    const heads = query.has("topic") ? entriesShown.slice(0,1) : featured(entriesShown, query);
    const headKeys = new Set(heads.map(accessKey));
    let rest = entriesShown.filter(entry => !headKeys.has(accessKey(entry)));
    const topic = query.get("topic");
    const edition = query.get("edition") || query.get("issue");
    const searching = isSearch(query);
    const heading = searching ? "历史搜索" : topic ? topicLabel(entries[0]?.story || {}) || "专题" : edition ? entries[0]?.edition.label || "简报" : "全球新闻";
    const general = !searching && !topic && !edition;
    const showWire = general && !archive.demo && rangeFor(query) === "24h" && !["channel","region","level"].some(key => query.has(key));
    const analysis = showWire && rest.find(({story}) => /宏观|金融|市场|经济|资本|产业|企业/.test(story.channel || story.category) && textList(story.impact || story.why).length);
    if (analysis) rest = rest.filter(entry => entry !== analysis);
    const topicRail = sideTopics(entriesShown, query);
    const recentTime = allEntries[0]?.time;
    const caption = topic || edition ? `${entries.length} 条 · 按本站收录时间倒序` : rangeCaption(query, entries);
    app.innerHTML = `<header class="section-head">${topic || edition ? '<a class="back" href="?r=24h">返回新闻流</a>' : ""}${general ? `<div class="edition-line"><h1 class="visually-hidden">全球新闻动态</h1><time>${esc(dayText(today))}</time><span>${recentTime != null ? `最近出刊 ${timeText(recentTime)}（北京时间）` : "北京时间"}</span></div>` : `<h1>${esc(heading)}</h1>`}
      ${general || searching ? "" : `<p class="range-caption">${esc(caption)}</p>`}${searching ? searchForm(query) : ""}<details class="edition-tools"${["channel","region","level"].some(key => query.has(key)) ? " open" : ""}><summary>筛选新闻</summary>${general ? rangeBar(query) : ""}${filters(entries, query)}</details></header>${highlights(heads, query)}
      ${showWire && topicRail ? `<div class="front-topics">${topicRail}</div>` : ""}
      ${showWire ? `<div class="front-columns"><section class="wire-preview"><header><h2>最新快讯</h2><a href="?view=wire">全部快讯</a></header><ul class="news-list" id="wire-preview"></ul></section>${analysis ? `<section class="market-read"><h2>市场观察</h2>${thumbnail(analysis.story)}<h3>${titledLink(analysis,query)}</h3><p>${esc(textList(analysis.story.impact || analysis.story.why)[0])}</p></section>` : ""}</div>` : ""}
      <div class="feed">${showWire ? "" : topicRail}<section aria-label="新闻列表">${emptySearch ? "" : `<div class="feed-meta"><h2>${searching ? "搜索结果" : topic ? "报道进展" : heads.length ? "更多新闻" : "全部新闻"}</h2><span class="count">${rest.length} 条</span></div>`}
      ${rest.length ? `<ul class="news-list">${rest.map(entry => topic ? `<li class="progress-row"><time datetime="${new Date(entry.time).toISOString()}">${timeText(entry.time)} 收录</time><article><h3>${titledLink(entry,query)}</h3><p>${esc(entry.story.update || entry.story.summary)}</p></article>${thumbnail(entry.story)}</li>` : row(entry, query)).join("")}</ul>` : `<p class="empty">${entriesShown.length ? "本时段的新闻已在上方列出。" : emptySearch ? "输入关键词，或选择日期、频道、地区。" : "当前范围没有匹配的新闻。"}</p>`}
      </section></div>`;
    const panel = showWire && app.querySelector("#wire-preview");
    if (panel) latestWire().then(data => {
      if (panel.isConnected) panel.innerHTML = data.items.slice(0,3).map(wireRow).join("");
    }).catch(() => { if (panel.isConnected) panel.innerHTML = '<li class="empty">快讯暂时无法读取。</li>'; });
  }
  function archiveDays() {
    const dated = new Map();
    for (const edition of editions) {
      const time = readTime(edition.publishedAt) ?? readTime(edition.windowEnd);
      if (time === null) continue;
      const date = dateOf(time);
      const items = dated.get(date) || [];
      items.push({edition, time});
      dated.set(date, items);
    }
    return [...dated].sort(([a], [b]) => b.localeCompare(a));
  }
  function defaultDailyDay() {
    const days = archiveDays();
    return days[0]?.[0] || today;
  }
  const dailyEntries = day => unique(allEntries.filter(entry => dateOf(entry.time) === day));
  function dailySelection(entries) {
    const byTopic = new Map();
    for (const entry of entries) {
      const {story} = entry;
      const rank = rankOrder.indexOf(story.level);
      if (rank < 0 || rank > 2) continue;
      const key = topicId(story) ? `topic:${topicId(story)}` : `story:${story.id}`;
      const group = byTopic.get(key) || {lead: entry, earlier: [], rank};
      if (group.lead !== entry) group.earlier.push(entry);
      group.rank = Math.min(group.rank, rank);
      byTopic.set(key, group);
    }
    const seenChannels = new Set();
    const sorted = [];
    for (const rank of [0, 1, 2]) {
      const repeated = [];
      for (const group of byTopic.values()) {
        if (group.rank !== rank) continue;
        const channel = group.lead.story.channel || group.lead.story.category;
        if (seenChannels.has(channel)) repeated.push(group);
        else sorted.push(group);
        seenChannels.add(channel);
      }
      sorted.push(...repeated);
    }
    const countMajor = sorted.filter(group => group.rank < 2).length;
    return sorted.slice(0, Math.min(7, Math.max(5, countMajor)));
  }
  function dailyItem(group, query) {
    const {lead, earlier} = group;
    const {story} = lead;
    const original = safeUrl(story.url);
    const importance = textList(story.why)[0];
    const related = earlier.length ? `<details class="daily-related" data-entry="${esc(accessKey(lead))}"><summary>同日相关报道（${earlier.length}）</summary><ul>${earlier.map(entry => `<li>${titledLink(entry, query)}</li>`).join("")}</ul></details>` : "";
    return `<li class="daily-item"><article>${thumbnail(story)}${storyMeta(lead)}<h2>${titledLink(lead, query)}</h2>
      <p>${esc(story.summary || story.update)}</p>
      ${importance ? `<p class="daily-importance">${esc(importance)}</p>` : ""}
      <div class="daily-links">
      ${original ? `<a href="${esc(original)}" target="_blank" rel="noopener noreferrer" aria-label="原始来源 · ${esc(story.title)}">${esc(story.source || "来源报道")}</a>` : ""}</div>
      ${related}</article></li>`;
  }
  function renderDaily(query) {
    const day = selectDay(query.get("day")) || defaultDailyDay();
    const dates = [...new Set([today, ...archiveDays().map(([date]) => date), day])].sort().reverse();
    const entries = dailyEntries(day);
    const selected = dailySelection(entries);
    const context = dailyQuery(day);
    app.innerHTML = `<header class="section-head"><h1>每日全球重大事件</h1>
      <p class="range-caption"><time datetime="${day}">${dayText(day)}</time> · ${day === today ? "持续更新" : "当日回顾"}</p>
      <div class="daily-controls"><form id="daily-date">
        <select name="day" aria-label="简报日期">${dates.map(date => `<option value="${date}"${date === day ? " selected" : ""}>${dayText(date)}${date === today ? "（今天）" : ""}</option>`).join("")}</select>
        <button type="submit">查看</button></form>
        <a href="${rangeUrl("date", day)}">查看当天全部新闻</a></div></header>
      ${selected.length ? `<ul class="daily-list" aria-label="精选事件">${selected.map(group => dailyItem(group, context)).join("")}</ul>` : '<p class="empty">这一天暂无可纳入简报的重大事件。</p>'}`;
  }
  function renderArchive() {
    app.innerHTML = '<header class="section-head"><h1>按日归档</h1></header>'
      + `<section class="archive-days" aria-label="归档日期">${archiveDays().map(([day, items]) => {
        const uniqueCount = new Set(items.flatMap(({edition}) => asArray(edition.stories).map(story => story.id))).size;
        return `<div class="day-summary"><a href="${rangeUrl("date", day)}">${dayText(day)}</a><span class="count">${items.length} 期 / ${uniqueCount} 条 · <a class="daily-archive-link" href="${href(dailyQuery(day))}">重大事件</a></span></div>
          <details><summary>查看原期次</summary><ul>${items.sort((a, b) => b.time - a.time).map(({edition, time}) => `<li><a href="${editionUrl(edition.id)}">${timeOf(time)} · ${esc(edition.label || edition.id)}</a></li>`).join("")}</ul></details>`;
      }).join("")}</section>`;
  }
  function articleNotes(story, alreadyShown) {
    const fields = [["本次更新", story.update], ["事件背景", story.background], ["为什么重要", story.why], ["可能影响", story.impact], ["后续观察", story.watch], ["证据边界", story.evidence]];
    return fields.map(([label, value]) => [label, alreadyShown ? newText(value, alreadyShown) : textList(value)]).filter(([, parts]) => parts.length);
  }
  const articleParagraphs = parts => parts.map(part => `<p>${esc(part)}</p>`).join("");
  const paragraphKey = part => part.trim().replace(/[\s。．.!！?？；;]+$/gu, "");
  function newText(value, seen) {
    return textList(value).filter(part => {
      const key = paragraphKey(part);
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }
  function articleTimeline(entry, query) {
    const id = topicId(entry.story);
    if (!id) return "";
    const previous = seriesFor(id).filter(other => other.story.id !== entry.story.id && other.time < entry.time)
      .slice(0, entry.story.level === "S" ? 5 : 3).reverse();
    if (!previous.length) return "";
    return `<h2>同专题此前进展</h2><ol class="article-timeline">${previous.map(other => `<li>
      <time datetime="${new Date(other.time).toISOString()}">${timeText(other.time)} 收录</time>
      ${titledLink(other, query)}${other.story.summary ? `<p>${esc(other.story.summary)}</p>` : ""}</li>`).join("")}</ol>`;
  }
  function articleContent(entry, query) {
    const {story} = entry;
    const explainer = story.explainerImage;
    const supportingImage = explainer?.credit && explainer.license && ["concept-illustration", "data-visual", "ai-illustration"].includes(explainer.kind)
      ? picture(story, true, explainer) : "";
    const seen = new Set(textList(story.summary).map(paragraphKey));
    const sections = asArray(story.sections).filter(section => section?.title).map(section => {
      const paragraphs = newText(section.paragraphs, seen);
      return paragraphs.length ? `<h2>${esc(section.title)}</h2>${articleParagraphs(paragraphs)}` : "";
    }).join("");
    const facts = sections + articleParagraphs(newText(story.details, seen));
    const notes = articleNotes(story, seen);
    const body = notes.map(([, paragraphs]) => articleParagraphs(paragraphs)).join("");
    const timeline = ["A", "S"].includes(story.level) ? articleTimeline(entry, query) : "";
    return facts + exhibitTables(story) + supportingImage + body + timeline;
  }
  function exhibitTables(story) {
    return asArray(story.exhibits).map(exhibit => {
      const rows = asArray(exhibit.items).filter(item => item && item.label != null && item.value != null);
      if (!exhibit.title || !rows.length) return "";
      const url = safeUrl(exhibit.source?.url);
      return `<h2>${esc(exhibit.title)}</h2><table><thead><tr><th scope="col">项目</th><th scope="col">${esc(exhibit.unit || "数值")}</th></tr></thead>
        <tbody>${rows.map(item => `<tr><th scope="row">${esc(item.label)}</th><td>${esc(item.value)}</td></tr>`).join("")}</tbody></table>
        ${exhibit.note || url ? `<p class="exhibit-note">${exhibit.note ? esc(exhibit.note) : ""}${exhibit.note && url ? " · " : ""}${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(exhibit.source.name || "数据来源")}</a>` : ""}</p>` : ""}`;
    }).join("");
  }
  function supportingVisuals(story) {
    const shot = story.sourceScreenshot;
    const source = safeUrl(shot?.creditUrl);
    const evidence = safeUrl(shot?.url, true) && source && new URL(source).origin !== production && shot?.credit && shot?.license
      ? `<details><summary>查看原始来源截图</summary>${picture(story, true, shot)}</details>` : "";
    const illustration = story.photo?.kind === "ai-illustration" && /^AI\s*示意图/u.test(story.photo.label || "") && story.photo.credit && story.photo.license
      ? `<details><summary>查看 AI 示意图</summary>${picture(story, true, {...story.photo})}</details>` : "";
    return `${evidence}${illustration}`;
  }
  function articleGlossary(story) {
    const entries = asArray(story.glossary).map(entry => {
      const term = typeof entry?.term === "string" ? entry.term.trim() : "";
      const definition = typeof entry?.definition === "string" ? entry.definition.trim() : "";
      const source = safeUrl(entry?.url);
      if (!term || !definition || !source) return "";
      const url = new URL(source);
      if (!/^(zh|en)\.wikipedia\.org$/u.test(url.host) || url.username || url.password || !/^\/wiki\/[^/]/u.test(url.pathname)) return "";
      return `<div><dt>${esc(term)}</dt><dd>${esc(definition)}<a href="${esc(source)}" aria-label="维基百科：${esc(term)}" target="_blank" rel="noopener noreferrer">维基百科</a></dd></div>`;
    }).filter(Boolean);
    return entries.length ? `<h2>名词解释</h2><dl class="article-glossary">${entries.join("")}</dl>` : "";
  }
  const savedKey = "global-news-saved-v1";
  function savedArticles() {
    try {
      const list = JSON.parse(window.localStorage.getItem(savedKey) || "[]");
      return new Set(Array.isArray(list) ? list : []);
    } catch { return new Set(); }
  }
  function renderSaved() {
    const saved = savedArticles();
    const entries = allEntries.filter(entry => saved.has(accessKey(entry)));
    app.innerHTML = `<header class="section-head"><h1>稍后读</h1></header>${entries.length
      ? `<ul class="news-list">${entries.map(entry => row(entry, new URLSearchParams({view:"saved"}))).join("")}</ul>`
      : '<p class="empty">在报道标题下点「收藏」，即可在这台设备上继续阅读。</p>'}`;
  }
  function renderDetail(query) {
    const entry = allEntries.find(item => item.edition.id === query.get("issue") && item.story.id === query.get("story"));
    const back = feedQuery(query);
    if (!entry) {
      app.innerHTML = `<section class="section-head"><h1>未找到这条新闻</h1><a class="back" href="${href(back)}">返回新闻流</a></section>`;
      return;
    }
    const {story} = entry;
    const inDaily = isDaily(back);
    const entries = inDaily ? dailySelection(dailyEntries(back.get("day"))).flatMap(group => [group.lead, ...group.earlier]) : matching(scope(back), back);
    const heads = inDaily ? [] : featured(entries, back);
    const headKeys = new Set(heads.map(accessKey));
    const ordered = [...heads, ...entries.filter(item => !headKeys.has(accessKey(item)))];
    const position = ordered.findIndex(item => accessKey(item) === accessKey(entry));
    const prev = position > 0 ? ordered[position - 1] : null;
    const next = position >= 0 ? ordered[position + 1] : null;
    const refs = [{url: story.url, name: story.source || "原始报道"}, ...asArray(story.sources)];
    const visited = new Set();
    const sources = refs.map(source => {
      const url = safeUrl(source?.url);
      if (!url || visited.has(url)) return "";
      visited.add(url);
      return `<li><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(source.name || source.label || source.source || url)}</a></li>`;
    }).join("");
    const topic = topicId(story);
    const reported = textList(story.reported)[0] || (readTime(story.reportedAt) !== null ? `${timeText(readTime(story.reportedAt))}（北京时间）` : "");
    const sameContext = history.state?.reader === true;
    app.innerHTML = `<article class="article"><a class="back" href="${href(back)}"${sameContext ? " data-back-feed" : ""}>返回${back.get("view") === "wire" ? "快讯" : back.get("view") === "saved" ? "稍后读" : isDaily(back) ? "每日重大事件" : isSearch(back) ? "搜索结果" : query.get("topic") ? "专题" : back.has("edition") ? "本期简报" : "新闻流"}</a>
      <div class="desk">${esc(story.channel || story.category)}</div><h1 tabindex="-1">${esc(story.title)}</h1><div class="byline">${safeUrl(story.url) ? `<a target="_blank" rel="noopener noreferrer" href="${esc(safeUrl(story.url))}">${esc(story.source || "来源报道")}</a>` : ""}${reported ? `<span>${esc(reported)}</span>` : ""}<button class="save-story" type="button" data-save="${esc(accessKey(entry))}" aria-pressed="${savedArticles().has(accessKey(entry))}">${savedArticles().has(accessKey(entry)) ? "已收藏" : "收藏"}</button></div><p class="dek">${esc(story.summary)}</p>${picture(story, true)}
      <div class="body">${articleContent(entry, back)}${supportingVisuals(story)}${articleGlossary(story)}
      ${sources ? `<h2>原文与来源</h2><ul class="all-links">${sources}</ul>` : ""}
      <p class="all-links">${topic ? `<a href="${topicUrl(topic)}">专题 · ${esc(topicLabel(story))}</a> · ` : ""}<a href="${editionUrl(entry.edition.id)}">查看本期简报</a></p></div>
      ${prev || next ? `<nav class="pager" aria-label="连续阅读"><div>${prev ? `<small>上一条</small>${titledLink(prev, back)}` : ""}</div><div>${next ? `<small>下一条</small>${titledLink(next, back)}` : ""}</div></nav>` : ""}</article>`;
  }
  function retainPosition(anchor) {
    const expanded = [...document.querySelectorAll("details[data-entry][open]")].map(item => item.dataset.entry);
    history.replaceState({...history.state, readingPosition: {y: scrollY, expanded, target: anchor?.getAttribute("href")}}, "");
  }
  function restorePosition(position) {
    if (!position) return;
    const saved = new Set(position.expanded);
    for (const detail of document.querySelectorAll("details[data-entry]")) detail.open = saved.has(detail.dataset.entry);
    requestAnimationFrame(() => {
      window.scrollTo(0, position.y);
      const target = [...app.querySelectorAll("a[data-open-story]")].find(link => link.getAttribute("href") === position.target);
      target?.focus({preventScroll: true});
    });
  }
  function render({restore = false} = {}) {
    const query = params();
    const savedView = query.get("view") === "saved";
    const archiveView = query.get("view") === "archive" || query.has("archive");
    const dailyView = isDaily(query);
    const searchView = isSearch(query) && !archiveView && !dailyView;
    for (const [id, active] of [["nav-saved", savedView], ["nav-feed", !savedView && !archiveView && !searchView && !dailyView], ["nav-daily", dailyView], ["nav-archive", archiveView], ["nav-search", searchView]]) {
      const link = document.getElementById(id);
      if (active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    if (query.get("story")) renderDetail(query);
    else if (savedView) renderSaved();
    else if (dailyView) renderDaily(query);
    else if (archiveView) renderArchive();
    else renderFeed(query);
    document.title = (app.querySelector("h1")?.textContent || "新闻流") + " · 全球新闻动态";
    if (restore && !query.get("story")) restorePosition(history.state?.readingPosition);
  }
  history.scrollRestoration = "manual";
  const latestTime = allEntries[0]?.time;
  if (latestTime != null) document.getElementById("footer-date").textContent = `最近出刊 ${dateOf(latestTime)} ${timeOf(latestTime)}（北京时间）`;
  document.addEventListener("click", event => {
    const save = event.target.closest("button[data-save]");
    if (save) {
      const saved = savedArticles();
      if (saved.has(save.dataset.save)) saved.delete(save.dataset.save);
      else saved.add(save.dataset.save);
      try {
        window.localStorage.setItem(savedKey, JSON.stringify([...saved]));
        const active = saved.has(save.dataset.save);
        save.textContent = active ? "已收藏" : "收藏";
        save.setAttribute("aria-pressed", String(active));
      } catch { save.textContent = "当前浏览器无法保存"; }
      return;
    }
    const anchor = event.target.closest("a");
    if (!anchor || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const fromDetail = params().has("story");
    if (anchor.hasAttribute("data-back-feed")) {
      event.preventDefault();
      history.back();
      return;
    }
    const url = anchor.getAttribute("href");
    if (url === "?view=wire") return;
    if (!url?.startsWith("?") || anchor.id === "nav-wire") return;
    const toDetail = anchor.hasAttribute("data-open-story");
    if (toDetail && !fromDetail) retainPosition(anchor);
    event.preventDefault();
    const state = toDetail && (history.state?.reader || !fromDetail) ? {reader: true} : {};
    if (toDetail && fromDetail && state.reader) history.replaceState(state, "", url);
    else history.pushState(state, "", url);
    render();
    window.scrollTo(0, 0);
    if (toDetail) app.querySelector("h1")?.focus({preventScroll: true});
  });
  app.addEventListener("change", event => {
    if (!event.target.matches("#filters select")) return;
    const query = feedQuery(params());
    const {name, value} = event.target;
    if (value) query.set(name, value);
    else query.delete(name);
    history.replaceState({}, "", `?${query}`);
    render();
    document.querySelector(`#filters select[name="${name}"]`)?.focus({preventScroll: true});
  });
  app.addEventListener("submit", event => {
    if (event.target.id === "daily-date") {
      event.preventDefault();
      const day = selectDay(new FormData(event.target).get("day"));
      if (!day) return;
      history.pushState({}, "", `?${dailyQuery(day)}`);
      render();
      window.scrollTo(0, 0);
      return;
    }
    if (event.target.id === "history-search") {
      event.preventDefault();
      const query = feedQuery(params());
      const values = new FormData(event.target);
      for (const name of ["q", "from", "to"]) {
        const value = values.get(name)?.trim();
        if (value) query.set(name, value);
        else query.delete(name);
      }
      history.pushState({}, "", `?${query}`);
      render();
      window.scrollTo(0, 0);
      return;
    }
    if (event.target.id !== "date-jump") return;
    event.preventDefault();
    const value = selectDay(new FormData(event.target).get("day"));
    if (!value) return;
    history.pushState({}, "", `?r=date&day=${value}`);
    render();
    window.scrollTo(0, 0);
  });
  window.addEventListener("popstate", () => render({restore: true}));
  render({restore: true});
}

function photoPriority(photo) {
  if (!photo?.url || !photo.credit || !photo.license) return 0;
  const label = photo.label || "";
  if (/数据图|海温图|图表|图解|截图|要点图|要点卡|摘要卡|信息图|文字卡|示意图/u.test(label)) return 0;
  if (photo.kind === "event-photo" || (!photo.kind && /现场/u.test(label) && !/非现场|非本/u.test(label))) return 2;
  if (photo.kind === "reference-photo" || photo.kind === "reference" || (!photo.kind && /资料图/u.test(label))) return 1;
  return 0;
}

function applyPhotoAdditions(archive, additions) {
  if (additions?.schema !== "NEWS_PHOTO_ADDITIONS_V1" || !Array.isArray(additions.photos)) return;
  const extras = new Map(additions.photos.filter(entry => entry?.photo?.url).map(entry => [JSON.stringify([entry.editionId, entry.storyId]), entry.photo]));
  for (const edition of archive.editions) {
    for (const story of edition.stories || []) {
      const photo = extras.get(JSON.stringify([edition.id, story.id]));
      if (photoPriority(photo) > photoPriority(story.photo)) story.photo = photo;
    }
  }
}
function applyEditorialAdditions(archive, additions) {
  if (additions?.schema !== "NEWS_EDITORIAL_ADDITIONS_V1" || !Array.isArray(additions.stories)) return;
  const updates = new Map(additions.stories.map(row => [JSON.stringify([row.editionId, row.storyId]), row]));
  const strings = value => (Array.isArray(value) ? value : [value]).filter(part => typeof part === "string" && part.trim());
  for (const edition of archive.editions) {
    for (const story of edition.stories || []) {
      const update = updates.get(JSON.stringify([edition.id, story.id]));
      if (!update) continue;
      for (const field of ["details", "background", "impact", "watch"]) {
        if (strings(update[field]).length) story[field] = [...new Set([...strings(story[field]), ...strings(update[field])])];
      }
      for (const [field, key] of [["sources", "url"], ["exhibits", "title"], ["glossary", "term"]]) {
        if (!Array.isArray(update[field])) continue;
        const current = Array.isArray(story[field]) ? story[field] : [];
        story[field] = [...new Map([...current, ...update[field]].filter(row => row?.[key]).map(row => [row[key], row])).values()];
      }
      if (Array.isArray(update.sections) && update.sections.length) story.sections = update.sections;
      if (update.explainerImage && !story.explainerImage) story.explainerImage = update.explainerImage;
    }
  }
}
async function getJson(path) {
  const response = await fetch(archiveOrigin ? new URL(path, archiveOrigin) : path, {cache: "no-cache", credentials: "same-origin"});
  if (!response.ok) throw new Error(response.status);
  return response.json();
}
async function loadNews() {
  try {
    const [archive, additions, editorial, corrections] = await Promise.all([
      getJson("./news-data.json"),
      getJson("./news-photo-additions.json").catch(() => null),
      getJson("./news-editorial-additions.json").catch(() => null),
      fetch("./corrections.json").then(response => response.json())
    ]);
    if (archive.schema !== "NEWS_MIRROR_V8" || !Array.isArray(archive.editions) || !archive.editions.length) throw new Error("Incomplete archive");
    applyPhotoAdditions(archive, additions);
    applyEditorialAdditions(archive, editorial);
    for (const correction of corrections) {
      const story = archive.editions.find(e => e.id === correction.edition)?.stories.find(s => s.id === correction.story);
      if (story && story.evidence === correction.previous && story.exhibits?.some(e => e.source?.url === correction.source)) {
        story.evidence = correction.replacement;
      }
    }
    startNews(archive);
  } catch {
    const app = document.getElementById("app");
    app.innerHTML = '<p class="empty" role="alert">新闻暂时无法读取。<button type="button">重新加载</button></p>';
    app.querySelector("button").addEventListener("click", loadNews, {once: true});
  }
}
watchImages(document.getElementById("app"));
const initialRoute = new URLSearchParams(location.search);
if (initialRoute.get("view") === "wire" && !initialRoute.has("story")) startWire();
else loadNews();
