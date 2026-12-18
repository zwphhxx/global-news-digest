"use strict";
const archiveOrigin = document.documentElement?.dataset.archiveOrigin || "";
const production = archiveOrigin || location.origin;
const dayFormatter = new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit"});
const timeFormatter = new Intl.DateTimeFormat("zh-CN", {timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
const readTime = value => Number.isFinite(Date.parse(value)) ? Date.parse(value) : null;
const readTimestamp = value => typeof value === "string" && /T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:\d{2})$/iu.test(value) ? readTime(value) : null;
const dateOf = value => dayFormatter.format(value);
const timeOf = value => timeFormatter.format(value);
const timeText = value => `${dateOf(value).slice(5).replace("-", "/")} ${timeOf(value)}`;
const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[char]);
// Keep short semantic units intact, with emergency breaks on very narrow cards.
const headlineWords = typeof Intl.Segmenter === "function" ? new Intl.Segmenter("zh", {granularity:"word"}) : null;
const headlineUnits = /(?:\d{1,3}(?:,\d{3})+|\d{1,8})(?:\.\d+)?(?:万亿|亿|万)?(?:个省份|个州|个月|美元|欧元|港元|亿元|元|人|例|架|宗|起|票|股|吨|家|天|年|月|日|州|省|个|%|％)|华盛顿特区|医疗补助|就业要求|定向增发|定增|暂缓执行|推迟执行|同意注册|雨雪冰冻|两轮|会商|向特定对象|人工智能/gu;
function headlineText(value) {
  const text = String(value ?? "");
  const unit = word => '<span class="headline-unit">' + esc(word) + '</span>';
  const words = part => !headlineWords || !/\p{Script=Han}/u.test(part) ? esc(part)
    : Array.from(headlineWords.segment(part), ({segment}) =>
        segment.length > 1 && segment.length <= 9 && /\p{Script=Han}/u.test(segment) ? unit(segment) : esc(segment)).join("");
  let output = "", last = 0;
  for (const match of text.matchAll(headlineUnits)) {
    output += words(text.slice(last, match.index)) + unit(match[0]);
    last = match.index + match[0].length;
  }
  return output + words(text.slice(last));
}
const imageRoute = null;
const routePaths = new Set(imageRoute?.paths);
const routeExceptions = new Set(imageRoute?.exceptions);
function routedImage(value) {
  if (!imageRoute || typeof value !== "string" ||
      !/^\/media\/(?:[a-f0-9]{64}\.(?:jpe?g|webp|png)|thumbs\/[a-f0-9]{64}-(?:320|480)\.webp)$/.test(value)) return "";
  const ready = routePaths.has(value.slice(1)) === imageRoute.allow;
  if (imageRoute.direct && imageRoute.fallback) {
    if (!ready) return imageRoute.reader + value;
    const useBackup = routeExceptions.has(value.slice(1)) !== imageRoute.preferBackup;
    return (useBackup ? imageRoute.fallback : imageRoute.base) + value;
  }
  if (ready && imageRoute.direct) return imageRoute.base + value;
  if (!imageRoute.proxy) return ready ? imageRoute.base + value : "";
  if (location.origin === imageRoute.proxy) return imageRoute.proxy + (ready ? "" : "/pending") + value;
  return (ready ? imageRoute.base : imageRoute.reader) + value;
}
function retryOriginal(event) {
  const img = event.target;
  const failed = img.currentSrc || img.src;
  if (!imageRoute || !failed || img.dataset.retried) return false;
  const origins = [imageRoute.base, imageRoute.reader, imageRoute.proxy, imageRoute.proxy + "/pending"];
  const origin = origins.find(site => site && failed.startsWith(site + "/media/"));
  if (!origin) return false;
  const path = failed.slice(origin.length);
  if (!routedImage(path)) return false;
  img.dataset.retried = "1";
  img.removeAttribute("srcset");
  if (imageRoute.direct && imageRoute.fallback) {
    img.src = imageRoute.fallback + path;
  } else if (!imageRoute.proxy) {
    img.src = new URL(archiveOrigin ? path : "." + path, archiveOrigin || document.baseURI).href;
  } else {
    // Cached pending pages may outlive their temporary local copy.
    const fallback = origin === imageRoute.proxy ? imageRoute.base : imageRoute.proxy;
    img.src = fallback + path;
  }
  event.stopImmediatePropagation();
  return true;
}
const safeUrl = (value, allowLocal = false) => {
  if (typeof value !== "string") return "";
  try {
    const media = allowLocal && routedImage(value);
    if (media) return media;
    const url = allowLocal && value.startsWith("/") && !value.startsWith("//") ? new URL(archiveOrigin ? value : "." + value, archiveOrigin || document.baseURI || location.origin) : new URL(value);
    if (allowLocal && value.startsWith("/") && url.origin === production) return url.href;
    return url.protocol === "https:" ? url.href : "";
  } catch {
    return "";
  }
};

function watchImages(app) {
  app.addEventListener?.("load", event => {
    if (event.target.tagName === "IMG" && event.target.naturalWidth) {
      event.target.closest("figure[data-image-pending]")?.removeAttribute("data-image-pending");
    }
  }, true);
  app.addEventListener?.("error", event => {
    if (event.target.tagName === "IMG" && !retryOriginal(event)) event.target.closest("figure")?.setAttribute("data-empty-image", "");
  }, true);
  // Pre-rendered article covers may finish before this deferred script runs.
  if (imageRoute?.fallback) {
    for (const target of app.querySelectorAll("img")) {
      if (target.complete && !target.naturalWidth) retryOriginal({target, stopImmediatePropagation() {}});
    }
  }
}

const searchCriteria = ["q", "from", "to", "region", "level", "channel"];
const searchHasCriteria = query => searchCriteria.some(key => query.get(key)?.trim());
const isColumnOnly = query => ["voices", "companies"].includes(query.get("area"));
const searchText = value => String(value ?? "").normalize("NFKC").toLowerCase();

function needsHistory(query) {
  if (query.has("search") && !query.has("story") && (isColumnOnly(query) || !searchHasCriteria(query))) return false;
  return ["archive", "daily", "saved"].includes(query.get("view"))
    || ["archive", "edition", "issue", "story", "topic", "search", "q"].some(key => query.has(key))
    || ["3d", "date"].includes(query.get("r"));
}

function startNews(archive, loadHistory, indexed = false) {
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
  let editions, allEntries, currentTime, today, yesterday, dayBefore;
  let newsReady = !indexed || Boolean(archive.editions.length);
  const topicEntries = new Map();
  function indexArchive(data) {
    editions = data.editions;
    archive = data;
    allEntries = editions
      .flatMap(edition => asArray(edition.stories).map((story, index) => ({story, edition, index, time: readTime(edition.publishedAt) ?? readTime(edition.windowEnd)})))
      .filter(entry => entry.time !== null && entry.story.id)
      .sort((first, second) => second.time - first.time || first.index - second.index);
    topicEntries.clear();
    for (const entry of allEntries) {
      const id = topicId(entry.story);
      if (!id) continue;
      if (!topicEntries.has(id)) topicEntries.set(id, []);
      topicEntries.get(id).push(entry);
    }
    for (const [id, entries] of topicEntries) topicEntries.set(id, unique(entries));
    const latest = data.calendarLatest ?? allEntries[0]?.time;
    currentTime = data.demo && latest != null ? latest : Math.max(Date.now(), latest ?? 0);
    today = dateOf(currentTime);
    yesterday = dateOf(currentTime - dayMs);
    dayBefore = dateOf(currentTime - 2 * dayMs);
    if (latest != null) document.getElementById("footer-date").textContent = `最近出刊 ${dateOf(latest)} ${timeOf(latest)}（北京时间）`;
  }
  indexArchive(archive);
  const siteRoute = () => `${location.pathname || ""}${location.search}${location.hash || ""}`;
  const contentPath = () => /\/articles\/([a-z0-9][a-z0-9-]*)\/(?:index\.html)?$/u.exec(location.pathname || "")?.[1];
  const params = () => {
    const query = new URLSearchParams(location.search);
    const id = indexed && contentPath();
    if (id) query.set("content", id);
    return query;
  };
  const accessKey = entry => JSON.stringify([entry.edition.id, entry.story.id]);
  const seriesFor = id => topicEntries.get(id) || [];
  const countTopic = id => loadHistory ? (Object.hasOwn(archive.topicCounts || {}, id) ? archive.topicCounts[id] : 0) : seriesFor(id).length;
  const selectDay = value => /^\d{4}-\d{2}-\d{2}$/.test(value || "") && (readTime(value) !== null) && new Date(value).toISOString().slice(0, 10) === value ? value : "";
  const rangeFor = query => rangeNames.has(query.get("r")) ? query.get("r") : query.get("r") === "date" && selectDay(query.get("day")) ? "date" : "24h";
  const href = query => `?${esc(query.toString())}`;
  const filterFields = ["channel", "region", "level"];
  const rangeQuery = (range, date, all = false, context = params()) => {
    const query = new URLSearchParams({r: range});
    if (all) {
      if (context.get("unread")==="1") query.set("unread","1");
      query.set("view", "all");
      for (const field of filterFields) if (context.get(field)) query.set(field, context.get(field));
    }
    if (range === "date") query.set("day", date);
    return query;
  };
  const rangeUrl = (range, date, all = false, context) => href(rangeQuery(range, date, all, context));
  const isSearch = query => query.has("search");
  const contentKinds = {news: "全球新闻", voice: "全球声音", company: "全球公司"};
  const kindForArea = {news: "news", voices: "voice", companies: "company"};
  const contentKind = kind => Object.hasOwn(contentKinds, kind);
  const contentHref = id => `./articles/${encodeURIComponent(id)}/`;
  const siteDestination = url => indexed ? new URL(url, document.baseURI) : url;
  const validContentId = id => typeof id === "string" && /^[a-z0-9][a-z0-9-]{0,195}$/u.test(id);
  const readIds = new Set();
  if (indexed) {
    try {
      for (const id of JSON.parse(localStorage.getItem("gnd.read.v1") || "[]")) {
        if (validContentId(id)) readIds.add(id);
      }
    } catch {}
  }
  const contentLink = item => `<a href="${esc(contentHref(item.contentId))}" data-content-id="${esc(item.contentId)}" aria-label="${esc(item.displayTitle || item.shortTitle || item.title)}">${headlineText(item.shortTitle || item.title)}</a>`;
  const contentTime = item => readTimestamp(item.collectedAt) ?? readTimestamp(item.windowEnd);
  const contentDate = item => selectDay(item.sourcePublishedAt)
    || dateOfOrEmpty(readTimestamp(item.sourcePublishedAt) ?? contentTime(item));
  const dateOfOrEmpty = time => time === null ? "" : dateOf(time);
  const homeRoute = query => !query.has("content") && !query.has("story") && !query.has("view") && !isSearch(query) && !isAllNews(query)
    && !["archive", "edition", "issue", "topic", "q"].some(key => query.has(key));
  const isDaily = query => query.get("view") === "daily";
  const reportColumns = {
    voices: {title: "全球声音", prefix: "voice", archive: "voices-reports"},
    companies: {title: "全球公司", prefix: "company", archive: "company-reports"},
  };
  const reportColumn = query => Object.hasOwn(reportColumns, query.get("view")) ? reportColumns[query.get("view")] : null;
  const isAllNews = query => query.get("view") === "all" ||
    (!query.has("view") && query.get("r") === "date") ||
    filterFields.some(key => query.get(key));
  const dailyQuery = day => new URLSearchParams({view: "daily", day});
  const feedQuery = query => {
    if (query.get("view") === "events") return new URLSearchParams(query);
    if (query.get("view") === "saved") return new URLSearchParams({view:"saved"});
    if (isDaily(query)) return dailyQuery(selectDay(query.get("day")) || defaultDailyDay());
    const column = reportColumn(query);
    if (column) {
      const copy = new URLSearchParams({view: query.get("view")});
      for (const suffix of ["Issue", "Day", "Query", "Page"]) {
        const key = column.prefix + suffix;
        if (query.has(key)) copy.set(key, query.get(key));
      }
      return copy;
    }
    const copy = new URLSearchParams();
    if (isSearch(query)) copy.set("search", "1");
    else if (query.get("view") === "all") copy.set("view", "all");
    for (const name of ["unread", "r", "day", "channel", "region", "level", "topic", "edition", "q", "from", "to", "area", "page"]) {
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
    return unique(allEntries.filter(entry => inRange(entry.time, query)));
  }
  function inRange(time, query) {
    const publishedDay = dateOf(time);
    switch (rangeFor(query)) {
      case "today": return publishedDay === today;
      case "yesterday": return publishedDay === yesterday;
      case "3d": return publishedDay >= dayBefore && publishedDay <= today;
      case "date": return publishedDay === query.get("day");
      default: return time >= currentTime - dayMs && time <= currentTime;
    }
  }
  function matching(entries, query) {
    const channel = query.get("channel");
    const region = query.get("region");
    const level = query.get("level");
    const words = searchText(query.get("q")).split(/\s+/u).filter(Boolean);
    return entries.filter(({story}) => {
      if (channel && (story.channel || story.category) !== channel) return false;
      if (region && !splitRegions(story.region).includes(region)) return false;
      if (level && story.level !== level) return false;
      if (!words.length) return true;
      const text = searchText([story.title, story.summary, story.update, story.source, topicLabel(story), ...textList(story.details), ...textList(story.background), ...textList(story.why), ...textList(story.impactScope), ...textList(story.impact), ...asArray(story.sections).flatMap(section => section ? [section.title,...textList(section.paragraphs)] : [])].filter(Boolean).join(" "));
      return words.every(word => text.includes(word));
    });
  }
  function featuredGroups(entries) {
    const groups = new Map();
    for (const entry of entries) {
      const {story} = entry;
      const rank = rankOrder.indexOf(story.level);
      if (rank < 0 || rank > 2) continue;
      const key = topicId(story) ? `topic:${topicId(story)}` : `story:${story.id}`;
      const priority = [1, 2, 3].includes(story.homepagePriority) ? story.homepagePriority : 0;
      const group = groups.get(key) || {latest: entry, rank, priority};
      group.rank = Math.min(group.rank, rank);
      group.priority = Math.max(group.priority, priority);
      groups.set(key, group);
    }
    return [...groups.values()].map(({latest, rank, priority}) => ({
      entry: latest, rank, priority, time: latest.time, column: "news",
    }));
  }
  function featured(entries) {
    return selectHomeStories(featuredGroups(entries)).map(item => item.entry);
  }
  function collectionTime(edition, compact = false) {
    const time = readTimestamp(edition.publishedAt);
    if (time === null) return "";
    const date = compact ? timeText(time) : `${dateOf(time)} ${timeOf(time)}（北京时间）`;
    return `<time class="collection-time" datetime="${new Date(time).toISOString()}"${compact ? ' title="本站收录时间（北京时间）"' : ""}>${compact ? "收录" : "本站收录"} ${date}</time>`;
  }
  function refreshTimes() {
    const now = Date.now();
    for (const stamp of app.querySelectorAll(".digest-story time.collection-time")) {
      const at = readTimestamp(stamp.dateTime);
      if (at === null) continue;
      const minutes = Math.floor((now-at)/60000);
      const absolute = `${dateOf(at)} ${timeOf(at)}（北京时间）`;
      stamp.title = "本站收录 " + absolute;
      stamp.setAttribute("aria-label",stamp.title);
      stamp.textContent = minutes < 0 || minutes >= 1440 ? "收录 " + timeText(at)
        : minutes === 0 ? "刚刚收录" : minutes < 60 ? minutes+"分钟前收录" : Math.floor(minutes/60)+"小时前收录";
    }
  }
  if (indexed) {
    window.setInterval(() => { if (!document.hidden) refreshTimes(); },60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshTimes(); });
  }
  function sourceTime(story) {
    const time = readTimestamp(story.reportedAt) ?? readTimestamp(story.reported);
    if (time !== null) return `<time datetime="${new Date(time).toISOString()}">原文 ${dateOf(time)} ${timeOf(time)}（北京时间）</time>`;
    const date = textList(story.reported)[0];
    return date ? `<span>原文 ${esc(date)}</span>` : "";
  }
  function storyMeta({story, edition}) {
    return `<div class="tagline"><span class="desk">${esc(story.channel || story.category)}</span><span>${esc(story.source)}</span>${collectionTime(edition, true) || sourceTime(story)}</div>`;
  }
  function mediaCaption(value) {
    if (typeof value !== "string") return "";
    const processingNote = /^(?:等比例缩小|等比缩小|已压缩|压缩后|已转码|WebP\s*(?:压缩|转码)|已裁切|待补图)$/iu;
    return value.split(/\s+·\s+/u).map(part => part.trim()).filter(part => part && !processingNote.test(part)).join(" · ");
  }
  function picture(story, photo = story.photo, placement = "detail", listPosition = null) {
    const url = safeUrl(photo?.url, true);
    const cover = photo === story.photo;
    if (!url || (cover && !photoPriority(photo))) return "";
    const caption = mediaCaption(photo.label);
    const source = safeUrl(photo.creditUrl);
    const licenseLink = safeUrl(photo.licenseUrl);
    const ref = (url, name) => url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a>` : esc(name);
    const illustration = photo.kind === "editorial-illustration" ? (caption.startsWith("AI 原理示意") ? "AI 原理示意" : "AI 主题插画") : "";
    const kind = illustration === "AI 原理示意" ? illustration : illustration ? "AI 插画"
      : photo.kind === "ai-illustration" || photo.kind === "concept-illustration" ? "AI 示意图"
      : photo.kind === "data-visual" ? "数据图" : photo === story.sourceScreenshot ? "来源截图"
      : photoPriority(photo) === 2 ? "现场照片" : "资料图";
    const hasSize = [photo.width, photo.height].every(value => Number.isInteger(value) && value > 0);
    const size = hasSize ? ` width="${photo.width}" height="${photo.height}"` : "";
    const small = placement === "thumbnail" || placement === "pick";
    const candidates = new Map();
    if (hasSize) candidates.set(photo.width, url);
    for (const variant of asArray(photo.variants)) {
      const file = safeUrl(variant?.url, true);
      if (file && Number.isInteger(variant.width) && variant.width > 0) candidates.set(variant.width, file);
    }
    const srcset = [...candidates].sort(([a], [b]) => a - b).map(([width, file]) => `${file} ${width}w`).join(", ");
    const sizes = placement === "thumbnail" && listPosition !== null
      ? (story.level === "S" ? "(max-width: 740px) calc(100vw - 32px)" : "(max-width: 740px) clamp(88px, 27vw, 104px)") + ", clamp(110px, 16vw, 190px)"
      : placement === "pick" ? "(max-width: 740px) 94vw, (max-width: 1000px) 44vw, 375px" : small ? "(max-width: 700px) clamp(92px, 29vw, 168px), clamp(110px, 16vw, 190px)" : placement === "lead"
      ? "(max-width: 740px) 94vw, (max-width: 1244px) 58vw, 740px" : "(max-width: 920px) 92vw, 850px";
    const responsive = srcset ? ` srcset="${esc(srcset)}" sizes="${sizes}"` : "";
    const alt = mediaCaption(photo.alt) || caption;
    const description = placement !== "detail" && illustration && alt ? `${illustration}：${alt}` : alt || kind;
    const detailCaption = caption.split(/\s*·\s*/u);
    if ([kind, illustration].includes(detailCaption[0])) detailCaption.shift();
    const notes = placement === "detail" ? [
      esc(detailCaption.join(" · ")),
      photo.credit && ref(source, photo.credit),
      photo.license && ref(licenseLink, photo.license)
    ].filter(Boolean).join(" · ") : "";
    const eager = !small || (listPosition !== null && listPosition < 3);
    const priority = placement === "lead" && listPosition === 0 ? ' fetchpriority="high"' : "";
    const pending = listPosition !== null ? " data-image-pending" : "";
    const full = placement === "detail";
    const chart = photo.kind === "data-visual" || /折线图|柱状图|趋势图|统计图/u.test(alt);
    const original = full ? `<a class="full-image" href="${esc(url)}" aria-label="查看原图" target="_blank" rel="noopener noreferrer">` : "";
    return `<figure class="${small ? "thumb-frame" : "cover"}"${pending}${chart ? " data-chart" : ""}>${original}<img class="${small ? "thumb" : ""}" src="${esc(url)}" alt="${esc(description)}"${size}${responsive} loading="${eager ? "eager" : "lazy"}"${priority} decoding="async">${full ? "</a>" : ""}<figcaption class="media-caption"><span class="media-kind">${kind}</span>${notes ? ` · ${notes}` : ""}</figcaption></figure>`;
  }
  const titledLink = (entry, context) => indexed
    ? contentLink({contentId: `news--${entry.story.id}`, title: entry.story.title})
    : `<a href="${storyUrl(entry, context)}" data-open-story aria-label="${esc(entry.story.title)}">${headlineText(entry.story.title)}</a>`;
  const thumbnail = story => picture(story, story.photo, "thumbnail");
  function topicLink(story, label) {
    const id = topicId(story);
    const count = countTopic(id);
    return count > 1 ? `<a class="reading-link" href="${topicUrl(id)}">${label || `查看 ${count} 条专题进展`}</a>` : "";
  }
  function highlightNotes(story) {
    const update = textList(story.update)[0] || textList(story.summary)[0];
    const why = textList(story.why)[0];
    return `${update ? `<p class="highlight-update"><strong>本次新增</strong> ${esc(update)}</p>` : ""}${why && paragraphKey(why) !== paragraphKey(update || "") ? `<p class="highlight-why"><strong>为什么重要</strong> ${esc(why)}</p>` : ""}`;
  }
  function highlightTitle(item, query) {
    return item.url
      ? `<a href="${item.url}">${esc(item.entry.story.title)}</a>`
      : titledLink(item.entry, query);
  }

  function highlights(items, query) {
    const [first, ...others] = items;
    if (!first) return '<p class="empty">当前时段没有可展示的要闻。</p>';
    const {entry} = first;
    const {story} = entry;
    const secondary = others.map(item => `<li data-home-source="${item.column}"><article>
      <div>${storyMeta(item.entry)}<h3>${highlightTitle(item, query)}</h3></div>${thumbnail(item.entry.story)}
      <div class="featured-notes">${highlightNotes(item.entry.story)}${item.column === "news" ? topicLink(item.entry.story) : ""}</div>
    </article></li>`).join("");
    return `<section aria-label="首页要闻"><article class="featured-lead" data-home-source="${first.column}">
      <div class="lead-heading">${storyMeta(entry)}<h2>${highlightTitle(first, query)}</h2></div>${picture(story, story.photo, "lead")}
      <div class="lead-notes">${highlightNotes(story)}${first.column === "news" ? topicLink(story) : ""}</div>
    </article>${secondary ? `<ul class="featured-list">${secondary}</ul>` : ""}</section>`;
  }
  function row(entry, query, index) {
    const {story} = entry;
    const brief = indexed && story.level === "C";
    const summary = indexed && story.level === "B"
      ? String(story.summary || "").match(/^[^。！？]*[。！？]?/u)?.[0] : story.summary;
    return `<li class="news-row" data-grade="${esc(story.level)}"><article class="digest-story">
      <div class="digest-copy">${storyMeta(entry)}<h2>${titledLink(entry, query)}</h2>
        ${brief || !summary ? "" : `<p class="summary">${esc(summary)}</p>`}</div>
      ${brief ? "" : picture(story, story.photo, "thumbnail", index)}</article></li>`;
  }
  function options(label, field, values, query) {
    const selected = query.get(field);
    const choices = selected && !values.includes(selected) ? [selected, ...values] : values;
    return `<select aria-label="${label}" name="${field}"><option value="">${label}</option>${choices.map(value => `<option value="${esc(value)}"${selected === value ? " selected" : ""}>${esc(value)}${field === "level" ? " 级" : ""}</option>`).join("")}</select>`;
  }
  function filters(entries, query) {
    const channels = [...new Set(entries.map(({story}) => story.channel || story.category).filter(Boolean))];
    const regions = [...new Set(entries.flatMap(({story}) => splitRegions(story.region)))].sort((a, b) => a.localeCompare(b, "zh"));
    return `<form class="filters" id="filters">${options("全部频道", "channel", channels, query)}${options("全部地区", "region", regions, query)}${options("全部级别", "level", rankOrder, query)}</form>`;
  }
  function rangeBar(query) {
    const range = rangeFor(query);
    return `<div class="range-links" role="group" aria-label="时间范围">${[...rangeNames].map(([id, label]) => `<a href="${rangeUrl(id, "", isAllNews(query), query)}"${range === id ? ' aria-current="page"' : ""}>${label}</a>`).join("")}</div>`;
  }
  function dateJump(query) {
    const date = rangeFor(query) === "date" ? query.get("day") : today;
    return `<form class="date-jump" id="date-jump"><input type="date" aria-label="指定日期（北京时间）" name="day" required value="${esc(date)}" max="${today}"><button type="submit">看这一天</button></form>`;
  }
  function rangeCaption(query, entries) {
    const date = rangeFor(query) === "today" ? today : rangeFor(query) === "yesterday" ? yesterday : selectDay(query.get("day"));
    const range = rangeFor(query);
    const dateLabel = date ? dayText(date) : range === "3d" ? `${dayText(dayBefore)} 至 ${dayText(today)}` : `${timeText(currentTime - dayMs)} 至 ${timeText(currentTime)}`;
    const issues = new Set(entries.map(entry => entry.edition.id)).size;
    return `${dateLabel} · 北京时间 · ${issues} 期 / ${entries.length} 条`;
  }
  function renderTopics(entries, query, counts) {
    if (query.get("topic") || isSearch(query)) return "";
    const topics = new Map();
    for (const {story} of entries) {
      const id = topicId(story);
      if (!id || topics.has(id)) continue;
      const count = counts?.[id] ?? countTopic(id);
      if (count > 1) topics.set(id, {label:topicLabel(story), count});
    }
    if (!topics.size) return "";
    return `<aside class="topic-rail" aria-labelledby="topic-box-heading">
      <header><h2 id="topic-box-heading">专题追踪</h2><button class="topic-toggle" type="button" aria-controls="topic-list" aria-expanded="false" hidden></button></header>
      <ul id="topic-list" class="topic-list">${[...topics].map(([id, info]) => `<li><a href="${topicUrl(id)}"><strong>${esc(info.label)}</strong><span>${info.count} 条进展</span></a></li>`).join("")}</ul></aside>`;
  }

  let topicPanel;
  let topicsExpanded = false;
  function updateTopicPreview() {
    if (!topicPanel) return;
    const {list, items, toggle} = topicPanel;
    // Measure uncropped rows so the collapsed view never cuts a topic in two.
    for (const item of items) item.hidden = false;
    const previewHeight = parseFloat(getComputedStyle(list).getPropertyValue("--topic-preview-height"));
    const limit = Math.max(list.getBoundingClientRect().top + previewHeight, items[0].getBoundingClientRect().bottom);
    const overflow = items.filter(item => item.getBoundingClientRect().bottom > limit + 0.5);
    if (!topicsExpanded && overflow.some(item => item.contains(document.activeElement))) topicsExpanded = true;
    for (const item of overflow) item.hidden = !topicsExpanded;
    toggle.hidden = !overflow.length;
    toggle.setAttribute("aria-expanded", String(topicsExpanded));
    toggle.textContent = topicsExpanded ? "收起专题" : `展开全部（${items.length}）`;
  }
  function searchForm(query) {
    const selected = searchArea(query);
    const hasFilters = searchHasCriteria(query) || Boolean(selected);
    const dateField = (name, label) => {
      const value = selectDay(query.get(name));
      return `<label class="search-field"><span>${label}</span><span class="search-date-control${value ? "" : " is-empty"}">
        <input type="date" name="${name}" value="${value}" max="${today}" aria-description="北京时间">
        <span class="search-date-placeholder" aria-hidden="true">不限</span>
      </span></label>`;
    };
    return `<form class="search-form history-search" id="history-search">
      <label class="search-field search-keyword"><span>关键词</span>
        <input type="search" name="q" placeholder="新闻、话题、公司或股票代码" value="${esc(query.get("q"))}" maxlength="160">
      </label>
      <label class="search-field search-area"><span>搜索范围</span><select name="area">${[
        ["", "全部栏目"], ["news", "全球新闻"], ...Object.entries(reportColumns).map(([view, column]) => [view, column.title])
      ].map(([value, label]) => `<option value="${value}"${value === selected ? " selected" : ""}>${label}</option>`).join("")}</select></label>
      ${dateField("from", "开始日期")}
      ${dateField("to", "结束日期")}
      <div class="search-actions"><button type="submit">搜索</button>${hasFilters ? '<a href="?search=1">清除筛选</a>' : ""}</div>
    </form>`;
  }
  let filtersExpanded = false;
  const filterLabel = open => open ? "收起" : "筛选";
  // The unindexed demonstration archive keeps its original news-only feature selection.
  function selectHomeStories(items) {
    const selected = [];
    const cutoff = 12;
    const prioritized = [...items].sort((a, b) => a.rank - b.rank || b.priority - a.priority || b.time - a.time);
    const haveImportant = prioritized.some(item => item.rank < 2);
    for (const item of prioritized) {
      if (item.rank > 0 && selected.length >= cutoff) break;
      if (item.rank === 2 && (haveImportant ? item.priority === 0 : selected.length >= 5)) continue;
      selected.push(item);
    }
    return selected;
  }

  const indexRequests = new Map();
  const validContent = item => validContentId(item?.contentId) && typeof item.title === "string" && contentKind(item.kind);
  function fetchIndex(path, schema, valid) {
    if (!indexRequests.has(path)) {
      indexRequests.set(path, getJson(`./${path}`).then(data => {
        if (data?.schema !== schema || !valid(data)) throw new Error("Invalid content index");
        return data;
      }).catch(error => {
        indexRequests.delete(path);
        throw error;
      }));
    }
    return indexRequests.get(path);
  }
  let homeIndex, homeChecked = 0;
  async function refreshHome() {
    if (!homeIndex || document.hidden || !homeRoute(params()) || Date.now()-homeChecked < 60000) return;
    homeChecked = Date.now();
    const previous = homeIndex;
    indexRequests.delete("home-index.json");
    try {
      await loadHomeIndex();
      if (!homeIndex.items.length && previous.items.length) homeIndex = previous;
      if (homeRoute(params()) && JSON.stringify(previous) !== JSON.stringify(homeIndex)) render();
    } catch { homeIndex = previous; }
  }
  document.addEventListener("visibilitychange", refreshHome);
  window.addEventListener("pageshow", refreshHome);
  window.setInterval?.(refreshHome, 300000);
  async function loadHomeIndex() {
    homeChecked = Date.now();
    homeIndex = await fetchIndex("home-index.json", "HOME_INDEX_V1", data => Array.isArray(data.items)
      && data.items.every(item => validContent(item) && asArray(item.related).every(validContent)));
  }
  function contentStory(item) {
    return {
      title: item.title,
      channel: item.channel || contentKinds[item.kind],
      source: item.sourceLabel || item.sources?.[0]?.label || "",
      reported: selectDay(item.sourcePublishedAt),
      reportedAt: item.sourcePublishedAt,
      level: item.importance,
      region: item.region,
      photo: item.media?.cover,
      topic: item.topicId ? {id: item.topicId, label: item.topicLabel} : null,
    };
  }
  function relatedContent(item) {
    const related = asArray(item.related);
    return related.length ? `<ul class="content-related" aria-label="同一事件的相关内容">${related.map(other =>
      `<li><span>${contentKinds[other.kind]}</span> ${contentLink(other)}</li>`).join("")}</ul>` : "";
  }
  const eventUrl = id => href(new URLSearchParams({view:"events", event:id}));
  const track = item => item.eventId && asArray(item.related).length
    ? `<a class="track" href="${eventUrl(item.eventId)}">事件追踪 · ${item.related.length+1} 篇 →</a>` : "";
  let eventIndex;
  function eventChart(item) {
    const chart=item.comparison;
    if (!chart?.values?.length) return "";
    const peak=Math.max(...chart.values.map(row=>row[1]));
    if (!(peak>0)) return "";
    return `<figure class="comparison"><figcaption>${esc(chart.label)}</figcaption>
      ${chart.values.map(([label,value])=>`<div>${esc(label)}<b>${Number(value).toLocaleString("zh-CN",{minimumFractionDigits:2})}</b>
      <i style="width:${value/peak*100}%"></i></div>`).join("")}
      <a href="${esc(safeUrl(chart.source))}" target="_blank" rel="noopener">原始数据 ↗</a></figure>`;
  }
  const followKey = "gnd.follows.v1";
  function follows() {
    try {
      const rows = JSON.parse(localStorage.getItem(followKey) || "[]");
      if (Array.isArray(rows) && rows.every(row => Array.isArray(row) && row.length === 2 &&
          row.every(value => typeof value === "string"))) return new Map(rows);
    } catch {}
    return null;
  }
  function checkpoint(topic, nodes, enabled = true) {
    const key = "gnd.progress.v1." + topic.id;
    try {
      if (!enabled) { localStorage.removeItem(key); return; }
      const keys = nodes?.map(node => node.key);
      if (keys?.length && keys.every(id => /^[a-f0-9]{24}$/.test(id))) {
        localStorage.setItem(key, JSON.stringify({version:topic.version, keys}));
      }
    } catch { /* Browsing without storage must remain possible. */ }
  }
  function changesSinceRead(topic, nodes, saved) {
    if (!unseen(topic,saved)) return null;
    try {
      const prior = JSON.parse(localStorage.getItem("gnd.progress.v1." + topic.id));
      if (prior?.version !== saved.get(topic.id) || !Array.isArray(prior.keys)
          || !nodes.every(node => /^[a-f0-9]{24}$/.test(node.key))) return null;
      const known = new Set(prior.keys);
      return nodes.filter(node => !known.has(node.key));
    } catch { return null; }
  }
  function saveFollow(topic, enabled) {
    const entries = follows();
    if (!entries) return false;
    if (enabled) entries.set(topic.id,topic.version);
    else entries.delete(topic.id);
    try {
      localStorage.setItem(followKey, JSON.stringify([...entries]));
      return true;
    } catch { return false; }
  }
  const followButton = (row, saved) => `<button class="follow" type="button" data-follow="${esc(row.id)}"
    aria-label="关注专题 ${esc(row.label)}" aria-pressed="${saved}">${saved ? "已关注" : "关注"}</button>`;
  const unseen = (row, saved) => saved?.has(row.id) && saved.get(row.id) !== row.version;
  const trackUrl = (tab, channel = "", page = 1) => {
    const q = new URLSearchParams({view:"events"});
    if (tab !== "latest") q.set("tab",tab);
    if (channel) q.set("channel",channel);
    if (page > 1) q.set("page",page);
    return href(q);
  };
  const trackCount = row => row.count === row.articles ? `${row.count} 条进展` : `${row.count} 条进展 · ${row.articles} 篇`;
  function frontTracking(rows) {
    if (!rows.length) return "";
    const saved = follows();
    return `<section class="front-tracking" aria-label="持续追踪"><div class="edition-title">持续追踪<a href="?view=events">全部追踪 →</a></div>
      ${rows.map(row => `<a class="tracking-link" href="${topicUrl(row.id)}"><span><strong>${esc(row.label)}</strong>
        ${unseen(row,saved)?'<em>有更新</em>':""}<small>${trackCount(row)}</small></span>${esc(row.change || row.headline)}</a>`).join("")}</section>`;
  }

  let trackingIndex, currentTopic;
  async function loadTracking(query, version) {
    const data = await fetchIndex("tracking.json", "TRACKING_V1", index => Array.isArray(index.topics)
      && index.topics.every(row => typeof row.id === "string" && typeof row.label === "string"
        && /^tracking\/[a-f0-9]{24}\.json$/u.test(row.path) && readTimestamp(row.updated) !== null));
    const row = data.topics.find(x => x.id === query.get("topic"));
    const detail = row && await fetchIndex(row.path, "TRACKING_TOPIC_V1", file => file.topic?.id === row.id && file.topic.version === row.version
      && Array.isArray(file.nodes) && file.nodes.length && file.nodes.every(node => Array.isArray(node.items)
      && node.items.length && node.items.every(validContent)) && Array.isArray(file.voices) && file.voices.every(validContent));
    if (version === renderVersion) {
      trackingIndex = data;
      currentTopic = detail;
    }
  }

  // Remember what existed separately from which articles were actually opened.
  const seriesMarks = new Map();
  try {
    for (const row of JSON.parse(localStorage.getItem("gnd.series.v1") || "[]")) {
      if (Array.isArray(row) && typeof row[0] === "string" && Array.isArray(row[1])) seriesMarks.set(row[0],row[1]);
    }
  } catch {}
  function seriesProgress(series) {
    const steps = asArray(series?.steps).filter(i => validContent(i) && readTimestamp(i.windowEnd) !== null);
    const seen = steps.map(i => readIds.has(i.contentId));
    const last = seen.lastIndexOf(true);
    const unread = steps.filter((i,n) => !seen[n]);
    const later = last < 0 ? [] : steps.slice(last+1);
    const prior = seriesMarks.get(series?.id);
    const added = prior ? unread.filter(i => !prior.includes(i.contentId)
      && readTimestamp(i.windowEnd) >= readTimestamp(prior[0])) : [];
    return {steps, last, unread, later, added};
  }

  function directoryRows(series) {
    return series.map(s => {
      const {steps,last,unread,later,added} = seriesProgress(s);
      if (steps.length < 2) return "";
      const newest = steps.at(-1);
      const target = later[0] || unread[0] || newest;
      const action = later.length ? "接上次读到的地方" : last<0 ? s.count>steps.length?"从近期进展读起":"从头读起"
        : unread.length ? "补读前情" : "重读最新进展";
      const status = added.length ? "上次读后新增 "+added.length+" 篇" : last<0 ? "" : later.length ? "还有 "+later.length+" 篇后续"
        : unread.length ? unread.length+" 篇前情未读" : s.count===steps.length ? "已读完" : "近期已读完";
      return `<article class="tracking-row series-row">
        <div class="tagline">${timeText(readTimestamp(newest.windowEnd))} · ${s.count} 篇 ${status?`<em>${status}</em>`:""}</div>
        <h2>${esc(s.label)}</h2>
        <p>${contentLink(newest)}</p>
        ${target===newest && last<0 ? "" : `<a class="series-action" data-content-id="${target.contentId}" href="${contentHref(target.contentId)}">${action} →</a>`}
      </article>`;
    }).join("");
  }

  function seriesReading(series, id) {
    const {steps,added} = seriesProgress(series);
    const current = steps.findIndex(i => i.contentId === id);
    if (current<0) return {};
    const step = steps[current], latest = series.latest;
    const next = steps[current+1], previous = steps[current-1];
    const earlier = steps.slice(0,current).find(i => !readIds.has(i.contentId));
    const resume = next || earlier;
    const newCount = added.length ? `上次读后新增 ${added.length} 篇` : "";
    const snapshot = [latest.windowEnd,...steps.map(i=>i.contentId),latest.contentId];
    seriesMarks.delete(series.id);
    seriesMarks.set(series.id,snapshot);
    try {localStorage.setItem("gnd.series.v1",JSON.stringify([...seriesMarks].slice(-150)));} catch {}
    const caption = newCount || (next ? "已有后续" : "最新进展");
    const follow = series.followUp;
    const supplement = follow && follow.contentId === latest.contentId && readTimestamp(follow.asOf) !== null
      ? `<details class="follow-update" data-entry="follow"><summary>后续核验　${timeText(readTimestamp(follow.asOf))} 收录</summary>
         <p>${esc(follow.text)}</p><a data-content-id="${latest.contentId}" href="${contentHref(latest.contentId)}">阅读更新与来源 →</a></details>` : "";
    const strip = `<details class="series-strip" data-entry="series">
      <summary><span>${esc(series.label)}</span><b>${series.start+current+1} / ${series.count}</b></summary>
      <ol start="${series.start+1}">${steps.map((i,n)=>`<li${current===n?' aria-current="step"':""}>
        <small>${timeText(readTimestamp(i.windowEnd))}　${current===n?"正在读":readIds.has(i.contentId)?"已读":""}</small>
        ${current===n?esc(i.title):contentLink(i)}</li>`).join("")}</ol>
      <a class="series-action" href="${trackUrl("series")}">浏览连续报道 →</a></details>
      <div class="series-brief"><strong>${caption}</strong>${next ? contentLink(latest) : esc(step.check || step.title)}${supplement}</div>`;
    const end = `<nav class="series-end" aria-label="连续阅读">
      ${next && step.check ? `<p>${esc(step.check)}</p>`:""}
      ${resume ? `<span>${next?"接着读下一篇":"补读前情"}</span><h3>${contentLink(resume)}</h3>` : ""}
      <div>${previous && previous !== resume ? `<a data-content-id="${previous.contentId}" href="${contentHref(previous.contentId)}">← 上一篇</a>`:""}
      <a href="${trackUrl("series")}">全部连续报道 →</a></div></nav>`;
    return {strip,end};
  }

  function renderTracking(query) {
    if (query.has("topic")) return renderTimeline(currentTopic);
    const saved = follows();
    const all = trackingIndex.topics;
    const unread = all.filter(row => unseen(row,saved)).length;
    const tabs = {latest:"最新进展", series:"连续报道", all:"全部专题", following:"我的关注"};
    const tab = Object.hasOwn(tabs,query.get("tab")) ? query.get("tab") : "latest";
    const channel = tab === "all" && query.get("channel") || "";
    const channels = [...new Set(all.map(row => row.channel))].sort((a,b) => a.localeCompare(b,"zh"));
    const entries = tab === "series" ? asArray(trackingIndex.series) : all.filter(row => tab === "following" ? saved?.has(row.id)
      : tab === "all" ? !channel || row.channel === channel : row.articles > 1);
    if (tab === "following") entries.sort((a,b) => Number(unseen(b,saved)) - Number(unseen(a,saved)));
    const pages = Math.ceil(entries.length/18);
    const page = Math.max(1, Math.min(pages, parseInt(query.get("page"),10) || 1));
    const empty = tab !== "following" ? "暂无符合条件的专题。" : saved
      ? '还没有关注的专题。<a class="reading-link" href="?view=events&amp;tab=all">浏览全部专题</a>' : "当前浏览器无法读取关注记录。";
    app.innerHTML = `<section class="tracking-page"><header><h1>追踪</h1><a class="reading-link" href="?view=events&amp;tab=events">关联事件 →</a></header>
      <nav class="tracking-tabs" aria-label="追踪栏目">${Object.entries(tabs).map(([key,label]) =>
        `<a href="${trackUrl(key)}"${key===tab?' aria-current="page"':""}>${label}${key==="following" && unread ? `<em>${unread}</em>`:""}</a>`).join("")}</nav>
      ${tab==="all" ? `<div class="tracking-filter"><select aria-label="按频道浏览专题" id="tracking-channel"><option value="">全部频道</option>
        ${channels.map(name=>`<option${name===channel?" selected":""}>${esc(name)}</option>`).join("")}</select>${entries.length} 个专题</div>`:""}
      ${tab==="series" ? directoryRows(entries.slice((page-1)*18,page*18)) || '<p class="empty">暂无连续报道。</p>' : entries.slice((page-1)*18,page*18).map(row=>`<article class="tracking-row">
        <div><div class="tagline"><span class="desk">${esc(row.channel)}</span>${timeText(readTimestamp(row.updated))} · ${trackCount(row)}
        ${unseen(row,saved)?"<em>有更新</em>":""}</div>
        <h2><a href="${topicUrl(row.id)}">${esc(row.label)}</a></h2></div>${followButton(row,Boolean(saved?.has(row.id)))}
        ${row.headline!==row.label?`<p>${esc(row.headline)}</p>`:""}</article>`).join("") || `<p class="empty">${empty}</p>`}
      ${pages>1?`<div class="tracking-pager">${page>1?`<a href="${trackUrl(tab,channel,page-1)}">上一页</a>`:""}${page} / ${pages}
        ${page<pages?`<a href="${trackUrl(tab,channel,page+1)}">下一页</a>`:""}</div>`:""}</section>`;
  }

  function renderTimeline(data) {
    const back = `<a class="back" href="?view=events"${history.state?.trackingReturn?" data-back-feed":""}>返回追踪</a>`;
    if (!data) {
      app.innerHTML = `<section class="tracking-page">${back}<h1>未找到该专题</h1></section>`;
      return;
    }
    const {topic, nodes, voices, terms} = data;
    const saved = follows();
    const delta = changesSinceRead(topic,nodes,saved);
    const markFailed = unseen(topic,saved) && !saveFollow(topic,true);
    if (saved?.has(topic.id) && !markFailed) checkpoint(topic,nodes);
    const updates = delta?.length
      ? `<section class="new-progress"><h2>上次阅读后新增 ${delta.length} 条进展</h2>
          ${delta.map(node => `<p><time>${timeText(readTimestamp(node.items[0].windowEnd))}</time>
            ${contentLink(node.items[0])}</p>`).join("")}</section>`
      : unseen(topic,saved) ? '<p class="range-caption">此专题自上次阅读后有更新。</p>' : "";
    const latest = nodes[0].items[0];
    const shown = new Set([latest.title,latest.summary]);
    function fact(title,text) {
      if (!text || shown.has(text)) return "";
      shown.add(text);
      return `<p><strong>${title}</strong>${esc(text)}</p>`;
    }
    const label = item => item.kind === "voice"
      ? ({statement:"公开发言",trend:"地区热搜",discussion:"社区讨论"}[item.format] || contentKinds.voice) : contentKinds[item.kind];
    const byline = item => `<div class="tagline"><span class="desk">${label(item)}</span>${esc(item.source)}　${timeText(readTimestamp(item.windowEnd))}</div>`;
    app.innerHTML = `<section class="tracking-page events-page">${back}
      <header><h1>${esc(topic.label)}</h1>${followButton(topic,Boolean(saved?.has(topic.id)))}</header>
      <p class="range-caption">${trackCount(topic)} · 按收录窗口倒序 · 北京时间</p>
      ${updates}
      ${markFailed?'<p role="alert">未能保存专题已读状态。</p>':""}
      <div class="tracking-brief"><div class="desk">最新进展</div><h2>${contentLink(latest)}</h2>${byline(latest)}
        ${latest.summary && latest.title!==latest.summary?`<p>${esc(latest.summary)}</p>`:""}
        ${fact("当前情况",data.status)}${eventChart(data)}${fact("接下来关注",data.watch)}</div>
      ${nodes.length>1 || nodes[0].items.length>1 ? `<section><h2>${nodes.length>1?"发展时间线":"相关报道"}</h2>${nodes.map(({items},i)=>{
        const first=items[0];
        if (i===0 && items.length===1) return "";
        return `<article>${i===0 ? "" : `${byline(first)}<h3>${contentLink(first)}</h3><p>${esc(first.summary)}</p>`}
          ${items.slice(1).map(item=>`<div class="other-view">${label(item)}　${contentLink(item)}</div>`).join("")}
          ${items.length>1 && first.eventId ? `<a class="track" href="${eventUrl(first.eventId)}">对照同一事件的报道 →</a>`:""}</article>`;
      }).join("")}</section>`:""}
      ${voices.length?`<section><h2>相关声音</h2>${voices.map(item=>`<article>${byline(item)}<h3>${contentLink(item)}</h3><p>${esc(item.summary)}</p></article>`).join("")}</section>`:""}
      ${terms.length || data.background?`<section><h2>背景知识</h2>${fact("",data.background)}
        ${terms.map(term=>`<details><summary>${esc(term.term)}${term.company?" · 公司资料":""}</summary><p>${esc(term.definition)}</p></details>`).join("")}</section>`:""}
      </section>`;
  }

  const showEvents = query => query.get("view")==="events" && (query.has("event") || query.get("tab")==="events");
  const trackingRoute = query => query.has("topic") || query.get("view")==="events";
  function renderEvents(query) {
    const id = query.get("event");
    const groups = eventIndex.groups.filter(group => !id || group[0].eventId === id);
    const heading = id ? groups[0]?.[0].title || "未找到该事件" : "关联事件";
    app.innerHTML = `<section class="events-page"><a class="back" href="?view=events"${history.state?.trackingReturn?" data-back-feed":""}>返回追踪</a>
      <h1>${esc(heading)}</h1><p class="range-caption">按本站收录窗口倒序 · 北京时间</p>
      ${groups.map(group => {
        const first = group[0];
        return `<section>${id ? "" : `<h2><a href="${eventUrl(first.eventId)}">${esc(first.title)} →</a></h2>`}
          ${first.topicId ? `<a class="reading-link" href="${topicUrl(first.topicId)}">相关专题 · ${esc(first.topicLabel)}</a>`:""}
          ${id ? eventChart(group.find(x=>x.comparison)||first) : ""}
          ${group.map((item,index)=>`<article><div class="tagline"><span class="desk">${contentKinds[item.kind]}</span>
            ${timeText(readTimestamp(item.windowEnd))}　${esc(item.sources?.[0]?.label)}</div>
            ${index ? `<h3>${contentLink(item)}</h3>` : ""}<p>${esc(item.summary)}</p>
            ${index ? "" : `<a class="reading-link" href="${contentHref(item.contentId)}" data-content-id="${item.contentId}">阅读全文 →</a>`}</article>`).join("")}</section>`;
      }).join("") || '<p class="empty">暂时没有关联报道。</p>'}</section>`;
  }
  // Inline editorial diagrams are separate from evidence and image credits.
  function briefDiagram(title, channel) {
    const seed = Array.from(title).reduce((n,c)=>(n*31+c.codePointAt(0))>>>0,0);
    let scene, bg, label;
    if (/小行星|天体力学|太空探测/.test(title)) {
      bg="#142b41"; label="轨道观测";
      scene=`<circle cx="380" cy="260" r="153" fill="#488c99"/><path d="M230 228Q286 76 442 124L421 148 384 158 372 184 320 196 306 230Z" fill="#99b8a8"/>
      <g transform="rotate(-27 227 135)" fill="none" stroke="#fae5b1"><ellipse cx="227" cy="135" rx="258" ry="64"/><ellipse cx="227" cy="135" rx="265" ry="91" stroke-dasharray="5 6"/></g>
      <path d="M94 85l32 -13 25 14 12 29-20 23-39 -4-21 -24Z" fill="#da8e5a"/><path fill="#955142" d="M83 110l29 9 31 -9 8 -24 12 29-20 23-39 -4Z"/><circle cx="115" cy="94" r="8" fill="#b86948"/>
      ${Array.from({length:34},(_,i)=>`<circle cx="${i*137%478}" cy="${i*i*37%190}" r="${i%3*.55+.6}" fill="#fff8da"/>`).join("")}`;
    } else if (/配送|物流|同日达|包裹/.test(title)) {
      bg="#e4d5b7"; label="包裹配送";
      scene=`<g transform="translate(0,72) skewY(12)"><path fill="#244b52" d="M0 0H480V118H0Z"/>${Array.from({length:23},(_,i)=>`<path stroke="#91b1ac" stroke-width="10" d="M${i*22} 6v105"/>`).join("")}</g>
      ${[[-25,32],[145,65],[315,99]].map(([x,y])=>`<g transform="translate(${x} ${y})"><path fill="#bf633e" d="M0 40l80 24v85L0 121Z"/><path fill="#89402e" d="M80 64l70 -39v85l-70 39Z"/><path fill="#f5af66" d="M0 40L70 0l80 25-70 39Z"/><path fill="#fff0cb" d="M32 50l70 -40 16 5-70 40v24l-16 -5Z"/></g>`).join("")}`;
    } else if (/地毯蟒|蟒蛇/.test(title)) {
      bg="#163e37"; label="蟒蛇";
      scene=`<g fill="#56866a">${[0,1,2,3,4,5].map(i=>`<ellipse cx="${i*95}" cy="${i%2?245:22}" rx="47" ry="123" transform="rotate(-38 ${i*95} ${i%2?245:22})"/>`).join("")}</g>
      ${[["#dda956",47,"none"],["#694234",39,"19 17"]].map(([c,w,d])=>`<path d="M-20 222C90 243 38 38 158 68S172 243 276 199S240 60 363 79" fill="none" stroke="${c}" stroke-width="${w}" stroke-dasharray="${d}"/>`).join("")}
      <ellipse cx="377" cy="82" rx="43" ry="28" fill="#e5ad57"/><circle cx="390" cy="73" r="6" fill="#202822"/>`;
    } else if (/道歉|信任修复/.test(title)) {
      bg="#e7d6bc"; label="沟通与信任";
      scene='<path fill="#a64536" d="M46 42h233v126H139l-50 42v-42H46Z"/><path fill="#256061" d="M200 103h230v120h-44v36l-48-36H200Z"/><path fill="#513a37" d="M200 103h79v65h-79Z"/><path stroke="#fff3d2" stroke-width="12" d="M85 84h118M85 119h79M287 147h105M287 181h69"/>';
    } else if (/人工智能|大模型|机器学习|软件|AI|芯片/i.test(title+" "+channel)) {
      bg="#182544"; label="信息处理";
      scene=Array.from({length:30},(_,i)=>{
        const x=i*17, y=140+62*Math.sin(i/3+seed);
        return `<path d="M${x} ${y}l52 -45v-90 M${x} ${y+16}l-52 45v100" stroke="${i%3?"#5999b4":"#f4bb7b"}" opacity=".7" fill="none" stroke-width="2"/><circle cx="${x}" cy="${y}" r="5" fill="#f4bb7b"/>`;
      }).join("")+'<rect x="168" y="68" width="144" height="144" rx="14" fill="#103049" stroke="#99dedc" stroke-width="4"/><rect x="189" y="89" width="102" height="102" fill="#419795"/><path d="M209 171V109H271M209 141H271V171" stroke="#94e3cd" stroke-width="7" fill="none"/>';
    } else if (/DNA|基因|生物|遗传/i.test(title+" "+channel)) {
      bg="#124c5a"; label="双螺旋";
      scene=Array.from({length:42},(_,i)=>{
        const x=i*12,y=Math.sin(i/3+seed)*85;
        return `<path d="M${x} ${140+y}V${140-y}" stroke="#a9d6c7" stroke-width="3"/><circle cx="${x}" cy="${140+y}" r="8" fill="#f8bd77"/><circle cx="${x}" cy="${140-y}" r="8" fill="#8cdbce"/>`;
      }).join("");
    } else {
      // A neutral section graphic, never presented as an event photograph.
      bg=["#183c53","#803e34","#285047","#373958"][seed%4]; label="栏目";
      const x=150+seed%180;
      scene=`<g transform="translate(${x} 140) rotate(${seed%60-30})" stroke="#eee2ca" fill="none" stroke-width="1.6"><circle r="119" fill="#fff" fill-opacity=".09"/>${[35,72,102].map(r=>`<ellipse rx="${r}" ry="119"/><ellipse ry="${r}" rx="119"/>`).join("")}<ellipse rx="249" ry="48" stroke="#eab772" stroke-width="4"/><circle cx="200" cy="-29" r="10" fill="#eab772"/></g>`;
    }
    return `<figure><svg role="img" aria-label="${label}示意图" viewBox="0 0 480 280" style="display:block;width:100%"><rect width="480" height="280" fill="${bg}"/>${scene}</svg><figcaption class="media-caption">${label==="栏目"?"栏目插画":"示意图"}</figcaption></figure>`;
  }

  function renderIndexedHome(query) {
    const newest = readTimestamp(homeIndex.asOf);
    if (newest !== null && newest > currentTime) {
      currentTime = newest;
      today = dateOf(newest);
      yesterday = dateOf(newest - dayMs);
      dayBefore = dateOf(newest - 2 * dayMs);
    }
    let items = homeIndex.items.filter(item => {
      const time = contentTime(item);
      return time !== null && inRange(time, query);
    });
    const range = rangeFor(query);
    const showArchive = !items.length && range === "24h" && homeIndex.items.length > 0;
    if (showArchive) items = homeIndex.items.slice(0,4);
    const briefsOnly = items.length > 0 && items.every(i => i.kind === "news" && ["B","C"].includes(i.importance));
    const title = showArchive ? "最近出刊 · 往期新闻" : (rangeNames.get(range) || "过去 24 小时") + (briefsOnly ? "新闻" : "要闻");
    const savedTopics = follows();
    const lead = items.find(item => item.frontRank?.lead) || (briefsOnly ? items[0] : null) || (homeIndex.leadId === undefined ? items[0] : null);
    const rest = items.filter(item => item !== lead);
    const hasFollows = savedTopics?.size > 0;
    const latest = asArray(homeIndex.latestIds).map(id=>rest.find(x=>x.contentId===id)).filter(Boolean);
    const secondary = rest.filter(item=>asArray(homeIndex.secondaryIds).includes(item.contentId));
    const picks = rest.filter(item=>!latest.includes(item) && !secondary.includes(item));
    function card(item, slot, index) {
      const story = contentStory(item);
      const desk = contentKinds[item.kind];
      const column = {news:"news",voice:"voices",company:"companies"}[item.kind];
      const compact = slot === "recent";
      const contextual = !briefsOnly && slot === "lead" && story.photo?.kind !== "event-photo";
      const art = picture(story, story.photo, compact ? "thumbnail" : slot, index) || (!story.photo && item.kind === "news" ? briefDiagram(item.title, item.channel) : "");
      const time = contentTime(item);
      const meta = compact ? `<div class="tagline"><span class="desk">${dateOf(time) === today ? timeOf(time) : timeText(time)}</span>${desk}</div>`
        : storyMeta({story:{...story,channel:desk},edition:{publishedAt:item.collectedAt}});
      const progress = item.progress;
      const update = progress?.change;
      const change = update && update !== item.summary && update !== item.title && update.length <= 100;
      const timeline = progress?.id && progress.count > 1
        ? `<div class="home-progress"><a href="${topicUrl(progress.id)}">${unseen(progress,savedTopics) ? "有更新 · " : ""}${esc(progress.count)} 条进展 →</a>${!compact && change ? `<span>${esc(update)}</span>` : ""}</div>` : "";
      const saved = slot === "lead" && readContentSaves().items.has(item.contentId);
      return `<article class="edition-${slot}" data-home-source="${column}"${contextual ? ' data-contextual="true"' : ""}>
        ${art ? `<div class="edition-photo">${art}</div>` : ""}
        <div>${meta}<h2>${contentLink(item)}</h2>
        ${!compact && item.summary ? `<p class="home-summary">${esc(item.summary)}</p>` : ""}
        ${slot === "lead" ? `<div class="lead-actions"><a href="${esc(contentHref(item.contentId))}" data-content-id="${esc(item.contentId)}">阅读全文 →</a>
          <a href="./read.html?start=${encodeURIComponent(item.contentId)}">连续阅读</a>
          <button class="save-story" data-save="${contentSaveToken(item.contentId)}" aria-pressed="${saved}">${saved?"已收藏":"收藏"}</button></div>` : ""}
        ${timeline}${track(item)}${relatedContent(item)}</div></article>`;
    }
    app.innerHTML = `<header class="edition-date"><h1>${esc(title)}</h1><span>${newest===null?"":dayText(dateOf(newest))+"　"+timeOf(newest)+" · 北京时间"}</span></header>
      ${hasFollows ? `<a class="my-topics" href="${trackUrl("following")}">我的关注　${savedTopics.size} 个专题 →</a>` : ""}
      <div id="homepage-reports">${items.length ? `<div class="edition-front"><div class="front-column">${lead ? card(lead,"lead",0) : ""}
        ${secondary.map(item=>`<h2 class="front-secondary">${contentLink(item)}</h2>`).join("")}
        ${frontTracking(asArray(homeIndex.tracking).filter(row=>inRange(readTimestamp(row.updated),query)))}</div>
        ${latest.length ? `<aside><div class="edition-title">最新动态<a href="?view=all&amp;r=24h">全球新闻 →</a></div>
        ${latest.map((item,i)=>card(item,"recent",i+1)).join("")}</aside>` : ""}</div>
        ${["news","voice","company"].map(kind=>{
          const group = picks.filter(item=>item.kind===kind);
          return group.length ? `<div class="edition-title">${contentKinds[kind]}</div>
          <div class="edition-grid">${group.map((item,i)=>card(item,"pick",i+5)).join("")}</div>` : "";
        }).join("")}`
        : '<p class="empty">当前时段没有可展示的要闻。</p>'}</div>
      <p class="all-news-link"><a class="reading-link" href="${rangeUrl(range, query.get("day"), true)}">查看全部新闻</a></p>`;
  }

  function renderTopic(query, entries) {
    const [latest] = entries;
    const heading = topicLabel(latest?.story || {}) || "专题";
    const story = latest?.story;
    const facts = story ? readingFacts(factRows([
      ["最新进展", story.update || story.summary],
      ["当前状态", story.status || story.summary],
      ["下一步看什么", story.watch]
    ])) : "";
    app.innerHTML = `<article class="topic-page"><header class="section-head">
      <a class="back" href="?r=24h">返回要闻</a><h1>${esc(heading)}</h1><p class="range-caption">${entries.length} 条进展 · 按本站收录时间倒序</p>
      ${facts}${latest ? `<p class="topic-latest">最新报道　${titledLink(latest, query)}</p>` : ""}
    </header><section class="feed" aria-label="专题时间线"><div class="feed-meta"><h2>完整专题时间线</h2></div>
      ${entries.length ? `<ol class="news-list">${entries.map(entry => `<li class="progress-row"><time datetime="${new Date(entry.time).toISOString()}">${timeText(entry.time)} 收录</time><article><h3>${titledLink(entry, query)}</h3><p>${esc(entry.story.update || entry.story.summary)}</p></article>${thumbnail(entry.story)}</li>`).join("")}</ol>` : '<p class="empty">目前没有可展示的专题报道。</p>'}
    </section></article>`;
  }
  function searchArea(query) {
    const value = query.get("area");
    if (["news", "voices", "companies"].includes(value)) return value;
    return filterFields.some(key => query.get(key)) ? "news" : "";
  }

  function searchColumnResults(view, column, reports, query) {
    const from = selectDay(query.get("from")), to = selectDay(query.get("to"));
    const words = searchText(query.get("q")).split(/\s+/u).filter(Boolean);
    const seen = new Set();
    return reports.flatMap(report => asArray(report.sections).flatMap((section, index) => {
      const time = readTime(report.windowEnd);
      const day = view === "companies" && selectDay(section.published) || (time === null ? "" : dateOf(time));
      if ((from && (!day || day < from)) || (to && (!day || day > to))) return [];
      const title = report.sections.length === 1 ? report.headline : section.title;
      const sources = [...asArray(section.sources), ...asArray(section.trendContext?.sources)].map(row => row?.label);
      const referenceTerms = [...asArray(section.glossary), ...asArray(section.companies), ...asArray(report.glossary)]
        .flatMap(entry => [entry.term, ...asArray(entry.aliases), entry.definition]);
      const text = searchText([title, ...asArray(section.searchTerms), ...asArray(section.paragraphs),
        section.trendContext?.text, ...sources, ...referenceTerms].join(" "));
      if (!words.every(word => text.includes(word))) return [];
      const key = section.eventId || `${report.id}:${index}`;
      if (seen.has(key)) return [];
      seen.add(key);
      const url = href(new URLSearchParams({view, [column.prefix + "Issue"]: report.id}));
      const summary = section.trendContext?.text || section.paragraphs?.[0] || "";
      return [`<li class="news-row">${day ? `<p class="range-caption"><time datetime="${day}">${dayText(day)}</time></p>` : ""}
        <h3><a href="${url}#article-section-${index + 1}">${esc(title)}</a></h3>
        ${summary ? `<p class="summary">${esc(summary)}</p>` : ""}</li>`];
    }));
  }

  function searchGroup(title, items, count = items.length) {
    return `<div class="feed-meta"><h2>${title}</h2><span class="count">${count} 条</span></div>
      ${items.length ? `<ul class="news-list">${items.join("")}</ul>` : '<p class="empty">没有符合条件的结果。</p>'}`;
  }

  function renderLegacySearch(query) {
    const area = searchArea(query);
    const active = searchHasCriteria(query);
    const entries = area === "" || area === "news" ? scope(query) : [];
    const groups = Object.entries(reportColumns).filter(([view]) => !area || view === area);
    app.innerHTML = `<header class="section-head list-header"><h1>搜索</h1>${searchForm(query)}
      ${area === "news" ? `<div class="edition-filters" id="edition-filters">${filters(entries, query)}</div>` : ""}
      </header>${active ? `<div class="search-results">${!area || area === "news"
        ? `<section>${searchGroup("全球新闻", matching(entries, query).map(entry => row(entry, query)))}</section>` : ""}
        ${groups.map(([view, column]) => `<section data-search-results="${view}"><div class="feed-meta"><h2>${column.title}</h2></div><p class="range-caption" role="status">正在搜索…</p></section>`).join("")}
      </div>` : '<p class="empty">输入关键词或选择日期，搜索各栏目的内容。</p>'}`;
    if (!active) return;
    for (const [view, column] of groups) {
      const panel = app.querySelector(`[data-search-results="${view}"]`);
      if (!panel) continue;
      loadReportData(column).then(data => {
        if (panel.isConnected) panel.innerHTML = searchGroup(column.title, searchColumnResults(view, column, data.reports, query));
      }).catch(() => {
        if (panel.isConnected) panel.querySelector("[role=status]").textContent = `${column.title}暂时无法搜索。可重新提交搜索。`;
      });
    }
  }

  function filteredContent(item, query) {
    const day = contentDate(item);
    const from = selectDay(query.get("from")), to = selectDay(query.get("to"));
    if ((from && (!day || day < from)) || (to && (!day || day > to))) return false;
    if (query.get("channel") && item.channel !== query.get("channel")) return false;
    if (query.get("region") && !splitRegions(item.region).includes(query.get("region"))) return false;
    return !query.get("level") || item.importance === query.get("level");
  }
  function relevance(item, words) {
    const title = searchText([item.displayTitle, item.shortTitle, item.title].filter(Boolean).join(" "));
    const terms = searchText(asArray(item.searchTerms).join(" "));
    const source = searchText(asArray(item.sources).map(source => source.label).join(" "));
    const summary = searchText(item.summary);
    const body = searchText(item.searchText);
    let score = words.length && title.includes(words.join(" ")) ? 20 : 0;
    for (const word of words) {
      if (title.includes(word)) score += 10;
      else if (terms.includes(word)) score += 7;
      else if (source.includes(word)) score += 5;
      else if (summary.includes(word)) score += 3;
      else if (body.includes(word)) score += 1;
      else return -1;
    }
    return score;
  }
  function groupedResults(items, query) {
    const day = item => contentDate(item);
    const words = searchText(query.get("q")).split(/\s+/u).filter(Boolean);
    const eligible = items.filter(item => filteredContent(item, query));
    const sorted = eligible.map(item => ({item, score: relevance(item, words)})).filter(row => row.score >= 0)
      .sort((a, b) => b.score - a.score || day(b.item).localeCompare(day(a.item))
        || a.item.contentId.localeCompare(b.item.contentId));
    const byEvent = new Map();
    const searchGroups = new Map();
    const eventKey = item => item.eventId ? `event:${item.eventId}` : `content:${item.contentId}`;
    for (const item of eligible) {
      const key = eventKey(item);
      if (!byEvent.has(key)) byEvent.set(key, []);
      byEvent.get(key).push(item);
    }
    for (const {item} of sorted) {
      const key = eventKey(item);
      if (!searchGroups.has(key)) searchGroups.set(key, {...item, related: byEvent.get(key)
        .filter(other => other.contentId !== item.contentId)});
    }
    return [...searchGroups.values()];
  }
  let searchState;
  async function loadUnifiedSearch(query, version = renderVersion) {
    const kind = kindForArea[searchArea(query)];
    const wanted = kind ? [kind] : Object.keys(contentKinds);
    const manifest = await fetchIndex("search-index.json", "SEARCH_INDEX_V1", data => data.indexes
      && Object.keys(contentKinds).every(kind => data.indexes[kind] === `search-${kind}.json`));
    const from = selectDay(query.get("from")), to = selectDay(query.get("to"));
    const partitioned = Array.isArray(manifest.parts) && manifest.parts.every(part =>
      contentKind(part.kind) && /^search\/\d{4}-\d{2}\/(news|voice|company)-\d+\.json$/.test(part.path) &&
      part.path.includes("/" + part.kind + "-") && selectDay(part.first) && selectDay(part.last)
      && Number.isInteger(part.count) && part.count > 0);
    const jobs = partitioned ? manifest.parts.filter(part => wanted.includes(part.kind)
      && (!from || part.last >= from) && (!to || part.first <= to))
      : wanted.map(kind => ({kind, path:manifest.indexes[kind]}));
    const items = [], unavailable = new Set();
    const matches = searchText(query.get("q")).split(/\s+/u).filter(Boolean);
    let loaded = 0;
    for (let i=0; i<jobs.length; i+=3) {
      if (version !== renderVersion) break;
      const batch = jobs.slice(i,i+3);
      const shards = await Promise.allSettled(batch.map(({path,kind,count}) =>
        fetchIndex(path, "CONTENT_ITEMS_V1", data => Array.isArray(data.items)
          && (!count || data.items.length === count) &&
          data.items.every(item => validContent(item) && item.kind === kind))));
      if (version !== renderVersion) break;
      shards.forEach((result, offset) => {
        if (result.status === "rejected") unavailable.add(batch[offset].kind);
        else {
          loaded++;
          items.push(...result.value.items);
        }
      });
      const panel = app.querySelector("#live-results") || app.querySelector(".empty[role=status]");
      if (panel && i+3 < jobs.length) {
        const preview = items.filter(item => filteredContent(item,query) && relevance(item,matches)>=0).slice(0,4);
        panel.innerHTML = "已检索 " + (i+3) + " / " + jobs.length + " 组，正在读取更早的报道…" +
          preview.map(item => '<span class="search-preview">'+contentLink(item)+'</span>').join("");
      }
    }
    if (!loaded && jobs.length && version === renderVersion) throw new Error("Search shards unavailable");
    // Limit retained historical shards in long-running tabs.
    const cached = [...indexRequests.keys()].filter(key => key.startsWith("search/"));
    for (const key of cached.slice(0,-12)) indexRequests.delete(key);
    return {items, unavailable:[...unavailable]};
  }
  function renderUnifiedSearch(query, resultsOnly = false) {
    const active = searchHasCriteria(query) || Boolean(searchArea(query));
    const news = searchArea(query) === "news";
    const results = active ? groupedResults(searchState.items, query) : [];
    const pageSize = 30;
    const pages = Math.max(1, Math.ceil(results.length / pageSize));
    const page = Math.min(pages, Math.max(1, Number.parseInt(query.get("page"), 10) || 1));
    const pageUrl = number => {
      const next = feedQuery(query);
      next.delete("page");
      if (number > 1) next.set("page", String(number));
      return href(next);
    };
    const warning = active && searchState.unavailable.length ? `<p class="empty" role="status">${searchState.unavailable.map(kind =>
      contentKinds[kind]).join("、")}部分内容暂时无法搜索，以下结果来自已读取的报道。 <button type="button" data-retry-content>重试</button></p>` : "";
    const items = results.slice((page - 1) * pageSize, page * pageSize).map(item =>
      `<li class="news-row"><div class="tagline"><span class="desk">${contentKinds[item.kind]}</span>${contentDate(item)
        ? `<time datetime="${contentDate(item)}">${dayText(contentDate(item))}</time>` : ""}</div>
        <h3>${contentLink(item)}</h3>${item.summary ? `<p class="summary">${esc(item.summary)}</p>` : ""}${relatedContent(item)}</li>`);
    const output = `${warning}${active ? `<div class="search-results">${searchGroup("搜索结果", items, results.length)}</div>`
      : '<p class="empty">输入关键词或选择日期，搜索各栏目的内容。</p>'}
      ${pages > 1 ? `<nav class="voices-report-nav" aria-label="搜索结果分页">${page > 1 ? `<a href="${pageUrl(page - 1)}">上一页</a>` : ""}
        <span>第 ${page} / ${pages} 页</span>${page < pages ? `<a href="${pageUrl(page + 1)}">下一页</a>` : ""}</nav>` : ""}`;
    if (resultsOnly) {
      app.querySelector("#live-results").innerHTML = output;
      return;
    }
    app.innerHTML = `<header class="section-head list-header"><h1>搜索</h1><button type="button" id="search-filter" aria-expanded="${Boolean(searchArea(query)||query.has("from")||query.has("to"))}">筛选</button>${searchForm(query)}
      ${active && news ? `<div class="edition-filters" id="edition-filters">${filters(searchState.items.map(item => ({story: contentStory(item)})), query)}</div>` : ""}</header>
      <div id="live-results">${output}</div>`;
  }

  function renderFeed(query) {
    const entries = scope(query);
    if (query.get("topic")) return renderTopic(query, entries);
    const entriesShown = matching(entries, query).filter(entry=>!indexed || query.get("unread")!=="1" || !readIds.has("news--"+entry.story.id));
    const edition = query.get("edition") || query.get("issue");
    const general = !edition;
    const showFilters = filtersExpanded;
    const recentTime = allEntries[0]?.time;
    if (general && !isAllNews(query)) {
      const news = featuredGroups(entriesShown);
      const headlines = selectHomeStories(news);
      const range = rangeFor(query);
      const caption = count => `${rangeNames.get(range) || "过去 24 小时"}要闻 · 精选 ${count} 条${recentTime != null ? ` · 新闻最近出刊 ${timeText(recentTime)}（北京时间）` : ""}`;
      app.innerHTML = `<header class="featured-header">
        <h1>首页</h1><p class="range-caption" id="homepage-caption">${caption(headlines.length)}</p>
      </header><div id="homepage-reports">${highlights(headlines, query)}</div>${renderTopics(entriesShown, query)}
      <p class="all-news-link"><a class="reading-link" href="${rangeUrl(range, query.get("day"), true)}">查看全部 ${entries.length} 条新闻</a></p>`;
      return;
    }
    const heading = edition ? entries[0]?.edition.label || "简报" : "全球新闻";
    const caption = edition ? `${entriesShown.length} 条 · 按本站收录时间倒序` : rangeCaption(query, entriesShown);
    const range = rangeFor(query);
    const brief = [rangeNames.get(range) || dayText(selectDay(query.get("day")) || today),
      ...filterFields.map(key=>query.get(key)), query.get("unread")==="1" && "未读", `${entriesShown.length} 条`].filter(Boolean).join(" · ");
    app.innerHTML = `<header class="section-head list-header news-heading">${edition ? '<a class="back" href="?view=archive">返回按期归档</a>' : ""}
      <div class="list-title-row"><h1>${esc(heading)}</h1>
        <button class="filter-toggle" type="button" aria-controls="edition-filters" aria-expanded="${showFilters}"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M3 7h4m5 0h9M3 17h9m5 0h4"/><circle cx="9.5" cy="7" r="2.5"/><circle cx="14.5" cy="17" r="2.5"/></svg><span>${filterLabel(showFilters)}</span></button>
      </div>${general ? `<p class="range-caption compact-range">${esc(brief)}</p>` : ""}
      <p class="range-caption${general ? " exact-range" : ""}">${esc(caption)}</p>
      <div class="edition-filters" id="edition-filters"${showFilters ? "" : " hidden"}>${general ? rangeBar(query) : ""}${filters(entries, query)}${general ? dateJump(query) : ""}${indexed ? `<label class="unread"><input type="checkbox" id="unread" ${query.get("unread")==="1"?"checked":""}> 只看未读</label>` : ""}</div></header>
      <section class="feed news-feed" aria-label="新闻列表">
      ${entriesShown.length ? `<ul class="news-list">${entriesShown.map((entry, index) => row(entry, query, index)).join("")}</ul>` : '<p class="empty">当前范围没有匹配的新闻。</p>'}
      </section>`;
  }
  function archiveDays() {
    if (archive.calendar) return archive.calendar.map(row => [row.day, row.editions.map(edition => ({
      edition, time:readTime(edition.publishedAt) ?? readTime(edition.windowEnd)
    })), row.count]);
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
        <a href="${rangeUrl("date", day, true)}">查看当天全部新闻</a></div></header>
      ${selected.length ? `<ul class="daily-list" aria-label="精选事件">${selected.map(group => dailyItem(group, context)).join("")}</ul>` : '<p class="empty">这一天暂无可纳入简报的重大事件。</p>'}`;
  }
  function renderArchive() {
    app.innerHTML = `<header class="section-head"><h1>按期归档</h1></header>`
      + `<section class="archive-days" aria-label="归档日期">${archiveDays().map(([day, items, total]) => {
        const uniqueCount = total ?? new Set(items.flatMap(({edition}) => asArray(edition.stories).map(story => story.id))).size;
        return `<div class="day-summary"><a href="${rangeUrl("date", day)}">${dayText(day)}</a><span class="count">${items.length} 期 / ${uniqueCount} 条 · <a class="daily-archive-link" href="${href(dailyQuery(day))}">重大事件</a></span></div>
          <details><summary>查看原期次</summary><ul>${items.sort((a, b) => b.time - a.time).map(({edition, time}) => `<li><a href="${editionUrl(edition.id)}">${timeOf(time)} · ${esc(edition.label || edition.id)}</a></li>`).join("")}</ul></details>`;
      }).join("")}</section>`;
  }
  function factRows(fields, seen = new Set()) {
    return fields.map(([label, value]) => [label, newText(value, seen)]).filter(([, paragraphs]) => paragraphs.length);
  }
  function readingFacts(rows, renderText = esc) {
    return rows.length ? `<dl class="reading-facts">${rows.map(([label, paragraphs]) =>
      `<div><dt>${esc(label)}</dt><dd>${articleParagraphs(paragraphs, renderText)}</dd></div>`).join("")}</dl>` : "";
  }
  function articleSources(story) {
    const indexed = new Map();
    for (const source of [{url: story.url, name: story.source || "原始报道"}, ...asArray(story.sources)]) {
      const url = safeUrl(source?.url);
      if (!url || indexed.has(url)) continue;
      indexed.set(url, {index: indexed.size + 1, name: source.name || source.label || source.source || url});
    }
    function links(urls) {
      const numbers = new Set(asArray(urls).map(url => indexed.get(safeUrl(url))?.index).filter(Boolean));
      return numbers.size ? `<sup class="article-citations">${[...numbers].map(index =>
        `<a href="#source-${index}" aria-label="查看来源 ${index}">[${index}]</a>`).join("")}</sup>` : "";
    }
    const list = [...indexed].map(([url, {index, name}]) => `<li id="source-${index}" tabindex="-1"><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a></li>`).join("");
    return {links, list};
  }
  function withCitations(html, links) {
    if (!html || !links) return html;
    return html.endsWith("</p>") ? html.slice(0, -4) + links + "</p>" : html + links;
  }
  const articleParagraphs = (parts, renderText = esc) => parts.map(part => `<p>${renderText(part)}</p>`).join("");
  function articleReportParagraphs(parts, renderText) {
    if (!parts.length) return "";
    const [opening, ...rest] = parts;
    const lead = /^[^。！？\r\n]{18,62}[。！？][”’」』）】]?/u.exec(opening)?.[0];
    if (!lead) return articleParagraphs(parts, renderText);
    return `<p><strong class="article-lead-sentence">${renderText(lead)}</strong>${renderText(opening.slice(lead.length))}</p>`
      + articleParagraphs(rest, renderText);
  }
  const paragraphKey = part => part.trim().replace(/[\s。．.!！?？；;]+$/gu, "");
  function newText(value, seen) {
    return textList(value).map(text => text.replace(/^(?:跨窗口补报|跨窗补报|独立补报)[。．，： ]*/u, "")).filter(part => {
      const key = paragraphKey(part);
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }
  function articleTopic(entry, query) {
    const {story} = entry;
    const series = seriesFor(topicId(story));
    const link = topicLink(story, `查看完整专题 · ${series.length} 条进展`);
    if (!link) return "";
    const previous = ["A", "S"].includes(story.level) ? series.filter(other => other.story.id !== story.id && other.time < entry.time)
      .slice(0, story.level === "S" ? 5 : 3).reverse() : [];
    const timeline = previous.length ? `<ol class="article-timeline">${previous.map(other => `<li>
      <time datetime="${new Date(other.time).toISOString()}">${timeText(other.time)} 收录</time>
      ${titledLink(other, query)}${other.story.summary ? `<p>${esc(other.story.summary)}</p>` : ""}</li>`).join("")}</ol>` : "";
    return `<section class="article-related"><header>${timeline ? "<h2>同专题此前进展</h2>" : ""}${link}</header>${timeline}</section>`;
  }
  function articleContent(story, seen, citations, renderText, format) {
    let sectionNumber = 0;
    const section = (label, copy, sourceUrls, style = "") => {
      if (!copy) return "";
      const id = `article-section-${++sectionNumber}`;
      return `<section class="article-section${style}"><h2 id="${id}" tabindex="-1">${esc(label)}</h2>${withCitations(copy, citations(sourceUrls))}</section>`;
    };
    const explainer = story.explainerImage;
    const supportingImage = explainer?.credit && explainer.license && ["concept-illustration", "data-visual", "ai-illustration"].includes(explainer.kind)
      ? picture(story, explainer) : "";
    const sections = asArray(story.sections).filter(part => part?.title).map(part => {
      const paragraphs = newText(part.paragraphs, seen);
      return section(part.title, articleReportParagraphs(paragraphs, renderText), part.sourceUrls);
    }).join("");
    const details = newText(story.details, seen);
    const facts = sections + (sections ? articleParagraphs(details, renderText) : articleReportParagraphs(details, renderText));
    const exhibits = exhibitTables(story, renderText);
    const fields = [["事件背景", "background"], ["为什么重要", "why"], ["影响范围", "impactScope"], [textList(story.impactScope).length ? "可能影响" : "影响范围与可能影响", "impact"], ["已核实与待确认", "evidence"]];
    if (format) {
      const additional = [["本次进展", "update"], ["当前状态", "status"], ...fields, ["后续观察", "watch"]];
      const context = additional.map(([, key]) => {
        const paragraphs = newText(story[key], seen);
        return paragraphs.length ? withCitations(articleParagraphs(paragraphs, renderText), citations(story.contextSources?.[key])) : "";
      }).join("");
      return facts + exhibits + supportingImage + (format === "brief" ? context : section("背景与后续", context));
    }
    const context = fields.map(([label, key]) => {
      const paragraphs = newText(story[key], seen);
      const style = key === "why" ? " article-importance" : key === "evidence" ? " article-evidence" : "";
      return section(label, articleParagraphs(paragraphs, renderText), story.contextSources?.[key], style);
    }).join("");
    return facts + exhibits + supportingImage + context;
  }
  function exhibitTables(story, renderText) {
    return asArray(story.exhibits).map((exhibit, index) => {
      const cellValue = value => typeof value === "string" || (typeof value === "number" && Number.isFinite(value));
      const itemRows = asArray(exhibit.items).filter(item => item && cellValue(item.label) && cellValue(item.value));
      const headers = itemRows.length ? ["项目", exhibit.unit || "数值"] : asArray(exhibit.headers);
      const rows = itemRows.length ? itemRows.map(({label, value}) => [label, value])
        : asArray(exhibit.rows).filter(row => Array.isArray(row) && row.length === headers.length && row.every(cellValue));
      if (!exhibit.title || !headers.length || !headers.every(cellValue) || !rows.length) return "";
      const id = `article-exhibit-${index + 1}`;
      const url = safeUrl(exhibit.source?.url);
      if (url && headers.length === 2 && rows.length >= 2 && rows.length <= 5 &&
          /^(环节|步骤|角色)$/.test(headers[0]) && rows.every(([k,v])=>String(k).length<=16 && String(v).length<=60)) {
        return mechanism({title:exhibit.title,steps:rows,kind:headers[0]==="角色"?"compare":"flow"},
          ` <a class="primer-source" href="${esc(url)}" target="_blank" rel="noopener noreferrer">来源 ↗</a>`)
          + (exhibit.note ? `<p class="exhibit-note">${esc(exhibit.note)}</p>` : "");
      }
      if (url && headers.length === 2 && rows.length >= 2 && rows.length <= 10 &&
          /^(时间|日期|时点|阶段|时间节点)$/.test(headers[0])) {
        return `<section class="reading-dates"><h2 id="${id}">${esc(exhibit.title)}</h2><dl>${rows.map(([when,what])=>
          `<div><dt>${renderText(String(when))}</dt><dd>${renderText(String(what))}</dd></div>`).join("")}</dl>
          <p class="exhibit-note">${esc(exhibit.note || "")} <a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(exhibit.source.name || "资料来源")}</a></p></section>`;
      }
      const numeric = url && itemRows.length > 1 && exhibit.unit && itemRows.every(({value}) => Number.isFinite(value));
      const comparable = numeric && itemRows.every(({value}) => value >= 0);
      const span = numeric && !comparable ? Math.max(...itemRows.map(i=>Math.abs(i.value))) : 0;
      const maximum = comparable ? Math.max(...itemRows.map(item => item.value)) : 0;
      const bar = value => span > 0 ? `<span aria-hidden="true" class="signed-chart"><i style="width:${50*Math.abs(value)/span}%;${value < 0?"right":"left"}:50%"></i></span>` : maximum > 0 ? `<meter class="reading-bar" min="0" max="${maximum}" value="${value}" aria-hidden="true"></meter>` : "";
      const body = rows.map(([rowLabel, ...values]) => `<tr><th scope="row">${renderText(rowLabel)}</th>${values.map(value =>
        `<td>${renderText(value)}${bar(value)}</td>`).join("")}</tr>`).join("");
      return `<h2 id="${id}">${esc(exhibit.title)}</h2><div class="article-table" role="region" aria-labelledby="${id}" tabindex="0">
        <table><thead><tr>${headers.map(value => `<th scope="col">${renderText(value)}</th>`).join("")}</tr></thead>
        <tbody>${body}</tbody></table></div>
        ${exhibit.note || url ? `<p class="exhibit-note">${exhibit.note ? renderText(exhibit.note) : ""}${exhibit.note && url ? " · " : ""}${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(exhibit.source.name || "数据来源")}</a>` : ""}</p>` : ""}`;
    }).join("");
  }
  function supportingVisuals(story) {
    const shot = story.sourceScreenshot;
    const source = safeUrl(shot?.creditUrl);
    const evidence = safeUrl(shot?.url, true) && source && new URL(source).origin !== production && shot?.credit && shot?.license
      ? `<details><summary>查看原始来源截图</summary>${picture(story, shot)}</details>` : "";
    const illustration = story.photo?.kind === "ai-illustration" && /^AI\s*示意图/u.test(story.photo.label || "") && story.photo.credit && story.photo.license
      ? `<details><summary>查看 AI 示意图</summary>${picture(story, {...story.photo})}</details>` : "";
    return `${evidence}${illustration}`;
  }
  function glossaryEntries(story) {
    const companies = [...asArray(story.companies), ...asArray(story.sections).flatMap(section => asArray(section.companies))];
    const sections = asArray(story.sections).flatMap(section => asArray(section.glossary));
    const entries = [...asArray(story.glossary), ...sections, ...companies.map(item => ({...item, type: "company"}))];
    const accepted = new Map();
    for (const entry of entries) {
      const term = typeof entry?.term === "string" ? entry.term.trim() : "";
      const definition = typeof entry?.definition === "string" ? entry.definition.trim() : "";
      const source = safeUrl(entry?.url);
      const isCompany = entry?.type === "company";
      const key = JSON.stringify([isCompany, term]);
      if (!term || !definition || !source || accepted.has(key)) continue;
      const url = new URL(source);
      if (url.username || url.password) continue;
      if (!isCompany && (!/^(zh|en)\.wikipedia\.org$/u.test(url.host) || !/^\/wiki\/[^/]/u.test(url.pathname))) continue;
      accepted.set(key, {term, definition, source, isCompany, example:entry.example, relevance:entry.relevance,
        aliases: textList(entry.aliases).map(alias => alias.trim()).filter(Boolean)});
    }
    return [...accepted.values()];
  }

  function explainTerm(entry) {
    return [["举个例子",entry.example],["放在本文看",entry.relevance]].filter(([,copy])=>typeof copy === "string" && copy)
      .map(([name,copy])=>`<span class="term-example"><b>${name}</b>${esc(copy)}</span>`).join("");
  }
  function termHighlighter(entries) {
    if (!entries.length) return esc;
    const terms = new Map(entries.map(({term}, index) => [term, index]));
    for (const [index, {aliases}] of entries.entries()) {
      for (const alias of aliases) if (!terms.has(alias)) terms.set(alias, index);
    }
    const patterns = [...terms.keys()].sort((a, b) => b.length - a.length)
      .map(term => term.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&"));
    const matches = new RegExp(patterns.join("|"), "gu");
    const wordCharacter = /^[a-zA-Z0-9_]$/u;
    const used = new Set();
    return value => {
      const text = String(value ?? "");
      let html = "";
      let position = 0;
      for (const match of text.matchAll(matches)) {
        const [term] = match;
        const end = match.index + term.length;
        if (wordCharacter.test(term[0]) && wordCharacter.test(text.charAt(match.index - 1))) continue;
        if (wordCharacter.test(term.at(-1)) && wordCharacter.test(text.charAt(end))) continue;
        const index = terms.get(term);
        if (used.has(index)) continue;
        used.add(index);
        const entry = entries[index];
        html += esc(text.slice(position, match.index)) +
          `<span class="article-term-wrap"><button class="article-term" type="button" aria-expanded="false" aria-controls="term-bubble-${index}" aria-describedby="term-bubble-${index}">${esc(term)}</button><span class="term-bubble" id="term-bubble-${index}" role="group" aria-label="词条释义" hidden><span class="term-bubble-copy"><strong>${esc(entry.term)}</strong><span>${esc(entry.definition)}</span>${explainTerm(entry)}<span class="term-actions"><a href="${esc(entry.source)}" target="_blank" rel="noopener noreferrer">${entry.isCompany ? "公司资料" : "维基百科"} ↗</a><button class="term-close" type="button">关闭</button></span></span></span></span>`;
        position = end;
      }
      return html + esc(text.slice(position));
    };
  }
  function articleGlossary(entries) {
    const glossary = entries.filter(entry => !entry.isCompany);
    if (!glossary.length) return "";
    const rows = glossary.map(entry => `<div><dt>${esc(entry.term)}</dt><dd>${esc(entry.definition)}${explainTerm(entry)} <a class="term-source" href="${esc(entry.source)}" target="_blank" rel="noopener noreferrer">维基百科 ↗</a></dd></div>`);
    return `<h2>名词解释</h2><dl class="article-glossary">${rows.join("")}</dl>`;
  }
  let activeTerm;
  let termCloseTimer;
  function closeTerm() {
    if (termCloseTimer !== undefined) clearTimeout(termCloseTimer);
    termCloseTimer = undefined;
    if (!activeTerm) return;
    activeTerm.bubble.hidden = true;
    activeTerm.button.setAttribute("aria-expanded", "false");
    activeTerm = null;
  }
  function dismissTerm() {
    const button = activeTerm?.button;
    closeTerm();
    button?.focus({preventScroll:true});
  }
  function positionTerm() {
    if (!activeTerm) return;
    const {button, bubble} = activeTerm;
    const target = button.getBoundingClientRect();
    const {clientWidth, clientHeight} = document.documentElement;
    if (target.bottom < 0 || target.top > clientHeight) {
      closeTerm();
      return;
    }
    const margin = 12;
    const gap = 8;
    const {width, height} = bubble.getBoundingClientRect();
    const center = target.left + target.width / 2;
    const left = Math.max(margin, Math.min(center - width / 2, clientWidth - width - margin));
    const above = target.top - height - gap >= margin || target.top > clientHeight - target.bottom;
    const desiredTop = above ? target.top - height - gap : target.bottom + gap;
    const top = Math.max(margin, Math.min(desiredTop, clientHeight - height - margin));
    bubble.dataset.placement = above ? "above" : "below";
    bubble.style.left = `${left}px`;
    bubble.style.top = `${top}px`;
    bubble.style.setProperty("--term-tail", `${Math.max(12, Math.min(center - left, width - 12))}px`);
  }
  function showTerm(wrapper, pinned = false) {
    if (activeTerm?.wrapper === wrapper) {
      if (termCloseTimer !== undefined) clearTimeout(termCloseTimer);
      termCloseTimer = undefined;
      activeTerm.pinned ||= pinned;
      return;
    }
    closeTerm();
    const button = wrapper.querySelector(".article-term");
    const bubble = wrapper.querySelector(".term-bubble");
    activeTerm = {wrapper, button, bubble, pinned};
    bubble.hidden = false;
    button.setAttribute("aria-expanded", "true");
    positionTerm();
  }
  const savedKey = "global-news-saved-v1";
  function savedArticles() {
    try {
      const list = JSON.parse(window.localStorage.getItem(savedKey) || "[]");
      return new Set(Array.isArray(list) ? list : []);
    } catch { return new Set(); }
  }
  const contentSavedKey = "global-news-content-saved-v2";
  const contentSaveToken = id => `content:${id}`;
  function readContentSaves() {
    try {
      const raw = window.localStorage.getItem(contentSavedKey);
      if (raw === null) return {items: new Set(), imported: new Set(), writable: true};
      const value = JSON.parse(raw);
      if (value.schema === 2 && Array.isArray(value.items) && value.items.every(validContentId)
          && Array.isArray(value.imported) && value.imported.every(key => typeof key === "string")) {
        return {items: new Set(value.items), imported: new Set(value.imported), writable: true};
      }
    } catch { /* Leave the original bookmarks undisturbed. */ }
    return {items: new Set(), imported: new Set(), writable: false};
  }
  function writeContentSaves(state) {
    if (!state.writable) return false;
    try {
      window.localStorage.setItem(contentSavedKey, JSON.stringify({schema: 2, items: [...state.items], imported: [...state.imported]}));
      return true;
    } catch { return false; }
  }
  function importSavedNews(resolve) {
    const saved = readContentSaves();
    let changed = false;
    for (const key of savedArticles()) {
      if (saved.imported.has(key)) continue;
      try {
        const [issue, story] = JSON.parse(key);
        if (!issue?.startsWith("issue-") || typeof story !== "string") continue;
        const resolved = resolve(issue, story);
        if (!validContentId(resolved)) continue;
        saved.items.add(resolved);
        saved.imported.add(key);
        changed = true;
      } catch { /* Unknown bookmark formats remain available to the legacy reader. */ }
    }
    if (changed) writeContentSaves(saved);
    return saved;
  }
  const aliasKey = (kind, issue, target) => `${kind}/${issue}/${target}`;
  const loadAliases = () => fetchIndex("legacy-index.json", "LEGACY_CONTENT_INDEX_V1",
    data => data.entries && typeof data.entries === "object" && !Array.isArray(data.entries));
  function legacyTarget(query, hash) {
    if (query.get("issue") && query.get("story")) return aliasKey("news", query.get("issue"), query.get("story"));
    const column = reportColumn(query);
    const section = /^#article-section-([1-9]\d*)$/u.exec(hash || "")?.[1];
    const report = column && query.get(column.prefix + "Issue");
    return report && section ? aliasKey(column.prefix, report, section) : null;
  }
  async function loadArticle(id) {
    if (!validContentId(id)) return null;
    try {
      return await fetchIndex(`articles/${id}/item.json`, "CONTENT_BODY_V1",
        data => validContent(data.item) && data.item.contentId === id && data.body && typeof data.body === "object");
    } catch (error) {
      if (String(error.message) === "404") return null;
      throw error;
    }
  }
  let activeArticle;
  let savedContentTitles = new Map();
  async function loadContentSaves() {
    let state = readContentSaves();
    if ([...savedArticles()].some(key => !state.imported.has(key) && key.startsWith('["issue-'))) {
      const {entries} = await loadAliases();
      state = importSavedNews((issue, story) => entries[aliasKey("news", issue, story)]);
    }
    const ids = [...state.items].reverse();
    const values = await Promise.allSettled(ids.map(loadArticle));
    savedContentTitles = new Map(ids.map((id, index) => {
      const value = values[index];
      return [id, value.status === "fulfilled" ? value.value?.item ?? null : null];
    }));
  }

  const savedReportKey = (view, issue) => JSON.stringify([view, issue]);
  const savedReportLists = new Map();
  function savedIssues(view) {
    return [...savedArticles()].flatMap(key => {
      try {
        const value = JSON.parse(key);
        return Array.isArray(value) && value[0] === view && typeof value[1] === "string" ? [value[1]] : [];
      } catch { return []; }
    });
  }
  function renderSaved() {
    const saved = savedArticles();
    const entries = indexed ? [] : allEntries.filter(entry => saved.has(accessKey(entry)));
    const groups = Object.entries(reportColumns).map(([view, column]) => {
      const ids = savedIssues(view);
      if (!ids.length) return "";
      const list = savedReportLists.get(view);
      const reports = Array.isArray(list) ? list : [];
      return `<section class="saved-column"><h2>${column.title}</h2><ul class="news-list">${ids.reverse().map(id => {
        const report = reports.find(item => item.id === id);
        const url = href(new URLSearchParams({view, [column.prefix + "Issue"]: id}));
        const date = readTime(report?.windowEnd);
        return `<li class="news-row">${date !== null ? `<p class="range-caption">${timeText(date)}（北京时间）</p>` : ""}<h3><a href="${url}">${esc(report?.headline || id)}</a></h3></li>`;
      }).join("")}</ul></section>`;
    }).join("");
    const individual = indexed && savedContentTitles.size ? `<section class="saved-column"><h2>文章</h2><ul class="news-list">${[...savedContentTitles].map(([id, item]) =>
      `<li class="news-row"><h3>${contentLink(item || {contentId:id, title:"该文章暂时无法读取"})}</h3></li>`).join("")}</ul></section>` : "";
    app.innerHTML = `<header class="section-head"><h1>收藏</h1></header>${individual}${entries.length
      ? `<section class="saved-column"><h2>全球新闻</h2><ul class="news-list">${entries.map(entry => row(entry, new URLSearchParams({view:"saved"}))).join("")}</ul></section>`
      : ""}${groups || (entries.length || individual ? "" : '<p class="empty">在新闻、全球声音或全球公司的详情页点「收藏」。</p>')}`;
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
    const curated = !inDaily && !isSearch(back) && !isAllNews(back) && !["topic", "edition", "issue", "view"].some(key => back.has(key));
    const ordered = curated ? featured(entries) : entries;
    const position = ordered.findIndex(item => accessKey(item) === accessKey(entry));
    const prev = position > 0 ? ordered[position - 1] : null;
    const next = position >= 0 ? ordered[position + 1] : null;
    const citations = articleSources(story);
    const seen = new Set();
    const terms = glossaryEntries(story);
    const renderText = termHighlighter(terms);
    const keyPoints = ["S", "A"].includes(story.level) ? factRows([
      ["本次新增", story.update], ["当前进展", story.status || story.summary], ["下一个观察节点", story.watch]
    ], seen) : [];
    const summary = newText(story.summary, seen);
    const dek = summary.length ? `<div class="dek">${articleParagraphs(summary, renderText)}</div>` : "";
    const quickNotes = readingFacts(keyPoints.length ? keyPoints : factRows([
      ["本次新增", story.update], ["当前进展", story.status], ["下一个观察节点", story.watch]
    ], seen), renderText);
    const body = articleContent(story, seen, citations.links, renderText);
    const sameContext = history.state?.reader === true;
    app.innerHTML = `<article class="article"><a class="back" href="${href(back)}"${sameContext ? " data-back-feed" : ""}>返回${reportColumn(back) ? reportColumn(back).title : back.get("view") === "saved" ? "收藏" : isDaily(back) ? "每日重大事件" : isSearch(back) ? "搜索结果" : query.get("topic") ? "专题" : back.has("edition") ? "本期简报" : isAllNews(back) ? "全部新闻" : "要闻"}</a>
      <div class="desk">${esc(story.channel || story.category)}</div><h1 tabindex="-1">${esc(story.title)}</h1><div class="byline">${safeUrl(story.url) ? `<a target="_blank" rel="noopener noreferrer" href="${esc(safeUrl(story.url))}">${esc(story.source || "来源报道")}</a>` : ""}${sourceTime(story)}${collectionTime(entry.edition)}<button class="save-story" type="button" data-save="${esc(accessKey(entry))}" aria-pressed="${savedArticles().has(accessKey(entry))}">${savedArticles().has(accessKey(entry)) ? "已收藏" : "收藏"}</button></div>${dek}${quickNotes}
      ${picture(story)}
      <div class="body">${body}${supportingVisuals(story)}${articleGlossary(terms)}
      ${citations.list ? `<h2>原文与来源</h2><ol class="all-links">${citations.list}</ol>` : ""}${articleTopic(entry, back)}</div>
      ${prev || next ? `<nav class="pager" aria-label="连续阅读"><div>${prev ? `<small>上一条</small>${titledLink(prev, back)}` : ""}</div><div>${next ? `<small>下一条</small>${titledLink(next, back)}` : ""}</div></nav>` : ""}</article>`;
  }
  function knownDate(label, value) {
    const precise = readTimestamp(value);
    const date = selectDay(value);
    if (precise !== null) return `<time datetime="${esc(value)}">${label} ${dateOf(precise)} ${timeOf(precise)}（北京时间）</time>`;
    return date ? `<time datetime="${date}">${label} ${dayText(date)}</time>` : "";
  }
  function companyCards(entries) {
    const companies = entries.filter(entry => entry.isCompany);
    if (!companies.length) return "";
    const rows = companies.map(({term, definition, source}) =>
      `<div><dt>${esc(term)}</dt><dd>${esc(definition)} <a href="${esc(source)}" target="_blank" rel="noopener noreferrer">资料来源</a></dd></div>`);
    return `<section class="company-cards"><h2>公司资料</h2><dl class="article-glossary">${rows.join("")}</dl></section>`;
  }
  function revisedDetails(revision) {
    const corrections = [...new Map(asArray(revision?.corrections).filter(row => row.reason)
      .map(row => [JSON.stringify([row.reason, row.sources]), row])).values()];
    if (!corrections.length) return "";
    return `<details class="revision-note"><summary>更正说明</summary>${corrections.map(row => `<p>${esc(row.reason)} ${asArray(row.sources).map((url, index) => {
      const source = safeUrl(url);
      return source ? `<a href="${esc(source)}" target="_blank" rel="noopener noreferrer">依据 ${index+1}</a>` : "";
    }).join(" ")}</p>`).join("")}</details>`;
  }
  function deskFigure(v, links) {
    if (!v) return "";
    let body = "";
    if (["radiant","colombia-venezuela"].includes(v.diagram) || /^atlas-[a-z-]+$/.test(v.diagram)) {
      const url = "./diagrams/" + v.diagram + ".svg";
      body = `<a href="${url}" class="full-image" target="_blank" rel="noopener"><img src="${url}" alt="${esc(v.title)}" width="620" height="${v.diagram==="radiant" ? 230 : 370}"></a>`;
    } else {
      const series = asArray(v.series);
      const tabs = series.map((s,i)=>`<button type="button" data-compare="${i}" aria-pressed="${i===0}">${esc(s.label)}</button>`).join("");
      const panels = series.map((s,i)=>{
        const high = Math.max(...s.bars.map(row=>row[1]));
        const bars = s.bars.map(([label,num]) => {
          const width = Math.min(100,Math.max(0,100*Number(num)/high));
          return `<div class="compare-row"><span>${esc(label)}</span><i aria-hidden="true" style="width:${width}%"></i><b>${esc(num)}${esc(s.unit||"")}</b></div>`;
        }).join("");
        return `<div data-series="${i}"${i ? " hidden" : ""}><strong>${esc(s.headline || s.label)}</strong>${bars}</div>`;
      }).join("");
      body = (series.length>1 ? `<div role="group" aria-label="切换比较基准" class="compare-tabs">${tabs}</div>` : "") + `<div aria-live="polite">${panels}</div>`;
    }
    const map = v.diagram && v.diagram !== "radiant" ? '　<a href="https://www.naturalearthdata.com/" rel="noopener" target="_blank">底图 Natural Earth</a>' : "";
    return `<figure class="desk-figure"><h2>${esc(v.title)}</h2>${body}<figcaption>${esc(v.caption)}${links([v.source])}${map}</figcaption></figure>`;
  }
  function firstEncounter(primer, links) {
    if (!primer) return "";
    const wiki = safeUrl(primer.wiki);
    const source = wiki ? `<a class="primer-source" href="${esc(wiki)}" target="_blank" rel="noopener noreferrer">维基百科 ↗</a>` : links(primer.refs);
    return `<aside class="primer" aria-label="第一次了解"><strong>第一次了解</strong>
      <p>${primer.term ? `<b>${esc(primer.term)}</b>　` : ""}${esc(primer.text)}${source}</p></aside>`;
  }

  function mechanism(diagram, source) {
    if (!diagram) return "";
    const flow = diagram.kind === "flow";
    return `<figure class="mechanism"><figcaption>${esc(diagram.title)}${source}</figcaption>
      <ol class="${flow?"steps-flow":"steps-compare"}">${diagram.steps.map(([key,value]) =>
        `<li><strong>${esc(key)}</strong><span>${esc(value)}</span></li>`).join("")}</ol></figure>`;
  }

  function explainReading(reading, renderText, links) {
    const answer = reading.answer;
    if (!answer) return "";
    return `<section class="article-section explanation"><h2>${esc(answer.question)}</h2>
      ${withCitations(articleParagraphs([answer.text], renderText),links(answer.refs))}
      ${reading.diagram ? mechanism(reading.diagram,links(reading.diagram.refs)):""}</section>`;
  }
  function readingBlocks(reading, renderText, links) {
    const timeline = reading.timeline;
    const dates = timeline ? `<section class="reading-dates"><h2>${esc(timeline.title)}</h2><dl>${timeline.rows.map(row =>
      `<div><dt>${esc(row.label)}</dt><dd>${renderText(row.text)}${links(row.refs)}</dd></div>`).join("")}</dl></section>` : "";
    return explainReading(reading,renderText,links) + deskFigure(reading.visual,links) + dates + reading.blocks.map(({heading, rows}) => {
      const copy = rows.map(row => withCitations(articleParagraphs(row.text, renderText), links(row.refs))).join("");
      if (!heading) return copy;
      if (heading === "核实说明") return `<details class="evidence-note"><summary>核实说明</summary>${copy}</details>`;
      return `<section class="article-section"><h2>${esc(heading)}</h2>${copy}</section>`;
    }).join("");
  }
  function standaloneArticle(record) {
    const backState = history.state?.contentReturn;
    const fallback = kind => kind === "voice" ? "view=voices" : kind === "company" ? "view=companies" : "view=all&r=24h";
    const back = new URLSearchParams(backState || fallback(record?.item.kind));
    const backLabel = history.state?.previousArticle ? "上一篇" : back.get("view") === "events" ? "追踪" : isSearch(back) ? "搜索结果" : back.get("view") === "saved" ? "收藏"
      : reportColumn(back)?.title || (isDaily(back) ? "每日重大事件" : back.has("topic") ? "专题" : "新闻");
    const backLink = `<a class="back" aria-label="返回${backLabel}" href="${href(back)}"${history.state?.reader ? " data-back-feed" : ""}>返回<span>${backLabel}</span></a>`;
    if (!record) {
      app.innerHTML = `<section class="section-head"><h1>未找到这条内容</h1>${backLink}</section>`;
      return;
    }
    const {item, body} = record;
    const sequence = seriesReading(record.series, item.canonicalId || item.contentId);
    if (item.canonicalId) readIds.add(item.canonicalId);
    readIds.delete(item.contentId);
    readIds.add(item.contentId);
    try { localStorage.setItem("gnd.read.v1", JSON.stringify([...readIds].slice(-1500))); } catch {}
    const story = {...body, ...contentStory(item), sources:item.sources};
    const terms = glossaryEntries(body);
    const renderText = termHighlighter(terms);
    const citations = articleSources(story);
    const seen = new Set();
    const summary = newText(item.summary, seen);
    const lead = summary.length ? `<div class="dek">${withCitations(articleParagraphs(summary, renderText), citations.links(record.reading?.leadRefs))}</div>` : "";
    const facts = record.reading ? readingBlocks(record.reading, renderText, citations.links)
      + exhibitTables(story, renderText) + (story.explainerImage?.credit && story.explainerImage.license ? picture(story,story.explainerImage) : "")
      : item.kind === "news" ? articleContent(story, seen, citations.links, renderText, item.format)
      : articleReportParagraphs(newText(body.paragraphs, seen), renderText)
        + articleParagraphs(newText(body.trendContext?.text, seen), renderText)
        + citations.links(asArray(body.trendContext?.sources).map(source => source.url));
    const brief = record.reading?.companyBrief;
    const ticker = brief?.ticker ? `　${esc(brief.issuer)}　${esc(brief.ticker)}` : "";
    const numbers = !record.reading?.visual && brief?.figures?.length
      ? `<dl class="filing-metrics">${brief.figures.map(([key,value])=>`<div><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl>` : "";
    const dates = [knownDate("原文发布", item.sourcePublishedAt), knownDate("事件时间", item.eventAt),
      knownDate("本站发布", item.sitePublishedAt), knownDate("本站收录", item.collectedAt),
      knownDate("收录时段",item.windowEnd)].filter(Boolean);
    const times = (dates[0] || "") + knownDate("修订", item.revision?.revisedAt);
    const metadata = dates.length > 1 ? `<div class="byline">${dates.slice(1).join("")}</div>` : "";
    const locator = item.legacyLocator;
    const saved = item.kind === "news" ? importSavedNews((issue, story) =>
      issue === locator.issueId && story === locator.storyId ? item.contentId : null) : readContentSaves();
    const isSaved = saved.items.has(item.contentId);
    const voiceType = {statement:"公开发言", trend:"地区热搜", discussion:"社区讨论"}[item.format];
    const paths = asArray(record.nextReads).filter(r => validContent(r) && r.contentId !== item.contentId);
    const ranked = paths.sort((a,b) => Number(readIds.has(a.contentId))-Number(readIds.has(b.contentId)));
    const selected = [], labels = new Set();
    for (const fresh of [true,false]) {
      const pool = ranked.filter(r => readIds.has(r.contentId) !== fresh);
      for (const r of pool) if (!labels.has(r.label)) { selected.push(r); labels.add(r.label); }
      for (const r of pool) if (!selected.includes(r)) selected.push(r);
    }
    const references = selected.slice(0,3).map(r => `<li><span>${esc(r.label)}　/　${contentKinds[r.kind]}${readIds.has(r.contentId) ? "　已读" : ""}</span>
      <h3>${contentLink(r)}</h3><p>${esc(r.reason)}</p></li>`);
    if (!references.length) {
      for (const row of asArray(body.relatedNews).filter(r => r?.edition && r.story).slice(0,3)) {
        references.push(`<li><a href="${href(new URLSearchParams({issue:row.edition, story:row.story}))}" data-open-story>${esc(row.title || "相关全球新闻报道")}</a></li>`);
      }
    }
    const more = item.topicId ? `<a class="reading-link" href="${topicUrl(item.topicId)}">专题 · ${esc(item.topicLabel || "查看进展")}</a>` : "";
    const glossary = companyCards(terms) + articleGlossary(terms);
    app.innerHTML = `<article class="article reading-page">
      <div class="read-progress" aria-hidden="true"></div>
      <div class="article-bar">${backLink}<button class="save-story" type="button"
      data-save="${contentSaveToken(item.contentId)}" aria-pressed="${isSaved}">${isSaved ? "已收藏" : "收藏"}</button>
      <button class="save-story" type="button" id="text-size" aria-label="调整正文字号">Aa</button></div>
      <header><p class="desk">${contentKinds[item.kind]}${ticker}${item.kind === "voice" && voiceType ? ` · ${voiceType}` : ""}</p>
      <h1 tabindex="-1">${headlineText(item.displayTitle || item.title)}</h1><div class="byline">${times}</div></header>
      ${lead}${firstEncounter(record.reading?.primer,citations.links)}${sequence.strip || ""}${record.reading?.visual || record.reading?.timeline ? "" : picture(story)}
      <div class="body"><div class="reading-copy">${numbers}${facts}${eventChart(item)}${supportingVisuals(story)}</div>
      ${sequence.end || ""}
      ${references.length ? `<section class="reading-next"><h2>接着读</h2><ul>${references.join("")}</ul></section>` : ""}
      <div class="reader-links"><a class="reading-link" href="./read.html?after=${encodeURIComponent(item.canonicalId || item.contentId)}">继续读下一篇 →</a>${track({...item,related:record.related})}${more}</div>
      ${glossary ? `<details class="reading-notes" data-entry="terms"><summary>名词与资料　${terms.length}</summary>${glossary}</details>` : ""}
      ${citations.list ? `<details class="reading-notes" data-entry="sources"><summary>报道依据与原文　${item.sources.length}</summary><ol class="all-links">${citations.list}</ol>${metadata}</details>` : ""}
      ${revisedDetails(item.revision)}</div></article>`;
    scheduleProgress();
  }

  let progressFrame;
  function scheduleProgress() {
    if (progressFrame || typeof requestAnimationFrame !== "function") return;
    progressFrame = requestAnimationFrame(() => {
      progressFrame = null;
      const bar = app.querySelector(".read-progress");
      if (!bar) return;
      const end = app.querySelector(".reading-copy").getBoundingClientRect().bottom + scrollY - innerHeight;
      bar.style.transform = "scaleX(" + (end <= 0 ? 1 : Math.min(1, Math.max(0, scrollY / end))) + ")";
    });
  }
  window.addEventListener("scroll", scheduleProgress, {passive:true});
  window.addEventListener("resize", scheduleProgress);
  app.addEventListener("toggle", scheduleProgress, true);
  app.addEventListener("load", scheduleProgress, true);
  function retainPosition(anchor) {
    const expanded = [...document.querySelectorAll("details[data-entry][open]")].map(item => item.dataset.entry);
    history.replaceState({...history.state, readingPosition: {y: scrollY, expanded, target: anchor?.getAttribute("href")}}, "");
  }
  function restorePosition(position) {
    if (!position) return false;
    const saved = new Set(position.expanded);
    for (const detail of document.querySelectorAll("details[data-entry]")) detail.open = saved.has(detail.dataset.entry);
    window.scrollTo(0, position.y);
    const target = [...document.querySelectorAll("a[href]")].find(link => link.getAttribute("href") === position.target && !link.closest("[hidden]"));
    target?.focus({preventScroll: true});
    return Boolean(target);
  }
  let archiveRequest, recentRequest;
  const reportRequests = new Map(), reportPages = new Map(), reportData = new Map();
  let reportCorrections;
  function reportKey(column, query) {
    const front = indexed && !["Issue","Day","Query","Page"].some(s => query.has(column.prefix + s));
    return column.archive + (front ? "-front" : "");
  }
  function loadReportData(column, key = column.archive) {
    if (!reportData.has(key)) {
      reportCorrections ||= getJson("./report-corrections.json").catch(() => {
        reportCorrections = null;
        return null;
      });
      const request = Promise.all([getJson(`./${key}.json`).catch(error => {
        if (key === column.archive) throw error;
        return getJson(`./${column.archive}.json`);
      }), reportCorrections]).then(([data, corrections]) => {
        if (!Array.isArray(data.reports)) throw new Error("Incomplete column archive");
        for (const report of data.reports) {
          for (const {photo} of [report, ...asArray(report.sections)]) {
            const small = photo && data.thumbnails?.[photo.url];
            if (small && Array.isArray(small.variants)) photo.variants = small.variants;
          }
        }
        return reviseReports(data, corrections, column.prefix);
      }).catch(error => {
        reportData.delete(key);
        throw error;
      });
      reportData.set(key, request);
    }
    return reportData.get(key);
  }
  let renderVersion = 0;
  let renderedRoute;
  const articleFragment = hash => /^#(?:source|article-section)-\d+$/u.test(hash || "") && document.getElementById(hash.slice(1));
  function focusFragment(target) {
    const container = target.closest?.("details");
    if (container) container.open = true;
    target.scrollIntoView();
    target.focus({preventScroll: true});
  }
  function render({restore = false, focus, scroll = false} = {}) {
    closeTerm();
    const query = params();
    const version = ++renderVersion;
    renderedRoute = siteRoute();
    const options = {restore, focus, scroll};
    const column = reportColumn(query);
    const awaitRoute = (request, label, failed, preserve = false) => {
      const body = `<p class="empty" role="status">${label}</p>`;
      if (!preserve) app.innerHTML = body;
      request.then(() => {
        if (version === renderVersion) renderPage(query, options);
      }).catch(() => {
        if (version !== renderVersion) return;
        const error = `<p class="empty" role="alert" data-content-error>${failed} <button type="button" data-retry-content>重试</button></p>`;
        if (preserve) {
          app.querySelector("[data-content-error]")?.remove();
          app.insertAdjacentHTML("beforeend", error);
        } else app.innerHTML = error;
        app.querySelector("button")?.focus({preventScroll: true});
      });
    };
    const alias = indexed && legacyTarget(query, location.hash);
    const content = indexed && query.get("content");
    if (content || alias) {
      const prerendered = Boolean(content && app.dataset?.contentId === content);
      const resolve = content ? Promise.resolve(content) : loadAliases().then(({entries}) => entries[alias]);
      const request = resolve.then(async id => {
        const article = await loadArticle(id);
        if (version !== renderVersion) return;
        if (prerendered && !article) throw new Error("Article data is unavailable");
        activeArticle = article;
        if (alias && article) {
          const context = history.state?.contentReturn || feedQuery(query).toString();
          const fragment = alias.startsWith("news/") && /^#(?:source|article-section)-\d+$/u.test(location.hash) ? location.hash : "";
          history.replaceState({...history.state, contentReturn:context}, "", siteDestination(contentHref(id) + fragment));
          query.set("content", id);
        }
      });
      awaitRoute(request, "正在读取文章…", "文章暂时无法读取。", prerendered);
      return;
    }
    if (indexed && query.get("view") === "saved") {
      const collections = Object.entries(reportColumns).filter(([view]) => savedIssues(view).length);
      const request = Promise.all([loadContentSaves(), ...collections.map(([view, desk]) => loadReportData(desk)
        .then(data => savedReportLists.set(view, data.reports), () => savedReportLists.set(view, [])))]);
      awaitRoute(request, "正在读取收藏…", "收藏暂时无法读取。");
      return;
    }
    if (indexed && trackingRoute(query) && !showEvents(query)) {
      awaitRoute(loadTracking(query,version), "正在读取专题…", "追踪内容暂时无法读取。");
      return;
    }
    if (indexed && showEvents(query)) {
      awaitRoute(fetchIndex("events.json", "EVENTS_V1", data=>Array.isArray(data.groups)
        && data.groups.every(group=>Array.isArray(group) && group.length>1 && group.every(validContent)))
        .then(data=>{ eventIndex=data; }), "正在读取事件…", "事件暂时无法读取。");
      return;
    }
    if (indexed && homeRoute(query)) {
      if (homeIndex) { renderPage(query, options); refreshHome(); }
      else awaitRoute(loadHomeIndex(), "正在读取要闻…", "首页要闻暂时无法读取。");
      return;
    }
    if (indexed && isSearch(query) && !query.has("story") && !column) {
      if (!searchHasCriteria(query) && !searchArea(query)) renderPage(query, options);
      else awaitRoute(loadUnifiedSearch(query).then(data => {
        if (version === renderVersion) searchState = data;
      }), "正在搜索…", "搜索暂时无法使用。");
      return;
    }
    if (column && !query.has("story")) {
      const requestKey = reportKey(column,query);
      if (reportPages.has(requestKey)) {
        renderPage(query, options);
        return;
      }
      app.innerHTML = `<p class="empty" role="status">正在读取${column.title}…</p>`;
      const moduleUrl = document.querySelector("script[data-voices-src]").dataset.voicesSrc;
      if (!reportRequests.has(requestKey)) {
        const request = Promise.all([import(moduleUrl), loadReportData(column,requestKey)]).then(([module, data]) => {
          reportPages.set(requestKey, query => module.renderVoices(app, query, data, report => termHighlighter(glossaryEntries(report)),
            (view, issue) => {
              const key = savedReportKey(view, issue);
              return {key, saved: savedArticles().has(key)};
            }, indexed));
        }).catch(error => {
          reportRequests.delete(requestKey);
          throw error;
        });
        reportRequests.set(requestKey, request);
      }
      reportRequests.get(requestKey).then(() => {
        if (version === renderVersion) renderPage(query, options);
      }).catch(() => {
        if (version !== renderVersion) return;
        app.innerHTML = `<p class="empty" role="alert">${column.title}暂时无法读取。<button type="button">重试</button></p>`;
        app.querySelector("button").addEventListener("click", () => render(options), {once: true});
      });
      return;
    }
    if (indexed && loadHistory && calendarRoute(query)) {
      const request = loadCalendarRoute(query).catch(() => loadHistory()).then(data => {
        if (version !== renderVersion) return;
        indexArchive(data);
        // A day slice must never stand in for the current feed after navigation.
        newsReady = !data.calendar;
        if (newsReady) loadHistory = null;
        recentRequest = null;
      });
      awaitRoute(request, "正在读取归档…", "新闻归档暂时无法读取。");
      return;
    }
    if (indexed && !newsReady && !needsHistory(query)) {
      recentRequest ||= loadRecentArchive().catch(error => {
        recentRequest = null;
        throw error;
      });
      awaitRoute(recentRequest.then(data => {
        if (version === renderVersion) {
          indexArchive(data);
          newsReady = true;
        }
      }), "正在读取最新新闻…", "最新新闻暂时无法读取。");
      return;
    }
    if (loadHistory && needsHistory(query)) {
      app.innerHTML = '<p class="empty" role="status">正在读取新闻归档…</p>';
      if (focus || restore) app.focus?.({preventScroll: true});
      archiveRequest ||= loadHistory().catch(error => {
        archiveRequest = null;
        throw error;
      });
      archiveRequest.then(data => {
        if (indexed && version !== renderVersion) return;
        indexArchive(data);
        newsReady = true;
        loadHistory = null;
        if (version === renderVersion) render(options);
      }).catch(() => {
        if (version !== renderVersion) return;
        app.innerHTML = '<p class="empty" role="alert">新闻归档暂时无法读取。<button type="button">重试</button></p>';
        const retry = app.querySelector("button");
        retry.addEventListener("click", () => render({...options, focus: focus || "h1"}), {once: true});
        retry.focus({preventScroll: true});
      });
      return;
    }
    if (query.get("view") === "saved" && !query.has("story")) {
      const missing = Object.entries(reportColumns).filter(([view]) => savedIssues(view).length && !savedReportLists.has(view));
      if (missing.length) {
        Promise.all(missing.map(([view, column]) => loadReportData(column)
          .then(data => savedReportLists.set(view, data.reports))
          .catch(() => savedReportLists.set(view, [])))).then(() => {
            if (version === renderVersion) renderPage(query, options);
          });
        app.innerHTML = '<p class="empty" role="status">正在读取收藏…</p>';
        return;
      }
    }
    renderPage(query, options);
  }
  function renderPage(query, {restore, focus, scroll}) {
    renderedRoute = siteRoute();
    if (app.dataset?.contentId) delete app.dataset.contentId;
    const savedView = query.get("view") === "saved";
    const archiveView = query.get("view") === "archive" || query.has("archive");
    const dailyView = isDaily(query);
    const searchView = isSearch(query) && !archiveView && !dailyView;
    const column = reportColumn(query);
    const articleKind = indexed && query.has("content") && activeArticle?.item.kind;
    const eventsView = indexed && trackingRoute(query);
    const newsArea = !eventsView && ((!column && !articleKind && !savedView && !searchView) || articleKind === "news");
    const homeView = newsArea && !articleKind && !archiveView && !dailyView && !isAllNews(query)
      && !query.has("topic") && !query.has("edition") && (!query.has("issue") || query.has("story"));
    for (const [id, active] of [
      ["nav-events", eventsView], ["nav-home", homeView], ["nav-feed", newsArea && !homeView], ["nav-voices", column?.prefix === "voice" || articleKind === "voice"], ["nav-companies", column?.prefix === "company" || articleKind === "company"],
      ["nav-saved", savedView],
      ["nav-search", searchView],
    ]) {
      const link = document.getElementById(id);
      if (!link) continue;
      if (active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    if (indexed && (query.get("content") || legacyTarget(query, location.hash))) standaloneArticle(activeArticle);
    else if (query.get("story")) renderDetail(query);
    else if (column) reportPages.get(reportKey(column,query))(query);
    else if (eventsView && showEvents(query)) renderEvents(query);
    else if (eventsView) renderTracking(query);
    else if (savedView) renderSaved();
    else if (dailyView) renderDaily(query);
    else if (archiveView) renderArchive();
    else if (searchView) {
      if (indexed) renderUnifiedSearch(query);
      else renderLegacySearch(query);
    } else if (indexed && homeRoute(query)) renderIndexedHome(query);
    else renderFeed(query);
    if (indexed) {
      refreshTimes();
      for (const a of app.querySelectorAll("a[data-content-id]")) {
        if (readIds.has(a.dataset.contentId)) a.classList.add("was-read");
      }
    }
    const list = app.querySelector("#topic-list");
    topicPanel = list ? {list, items:[...list.children], toggle:app.querySelector(".topic-toggle")} : null;
    if (topicPanel) {
      topicPanel.toggle.addEventListener("click", () => {
        topicsExpanded = !topicsExpanded;
        updateTopicPreview();
      });
      updateTopicPreview();
    }
    const heading = app.querySelector("h1");
    if (heading) heading.tabIndex = -1;
    document.title = (heading?.textContent || "新闻流") + " · 全球新闻动态";
    const readingReport = column && query.has(column.prefix + "Issue") && !query.has("story");
    const position = restore && history.state?.readingPosition;
    if (position && restorePosition(position)) return;
    const fragment = (readingReport || query.has("content") || (restore && query.has("story"))) && articleFragment(location.hash);
    if (fragment) {
      focusFragment(fragment);
      return;
    }
    if (scroll && !position) window.scrollTo(0, 0);
    if (focus) (app.querySelector(focus) || heading)?.focus({preventScroll: true});
  }
  history.scrollRestoration = "manual";
  document.addEventListener("click", event => {
    const follow = event.target.closest("button[data-follow]");
    if (follow) {
      const row = trackingIndex.topics.find(t => t.id === follow.dataset.follow);
      const enable = follow.getAttribute("aria-pressed") !== "true";
      if (!row || !saveFollow(row,enable)) {
        follow.textContent = "无法保存";
        return;
      }
      const nodes = currentTopic?.topic.id === row.id ? currentTopic.nodes : null;
      checkpoint(row,nodes,enable);
      if (params().get("tab")==="following") renderPage(params(),{focus:"h1"});
      else {
        follow.setAttribute("aria-pressed",String(enable));
        follow.textContent = enable ? "已关注" : "关注";
      }
      return;
    }
    if (event.target.id === "search-filter") {
      event.target.setAttribute("aria-expanded",String(event.target.getAttribute("aria-expanded")!=="true"));
      return;
    }
    const tab = event.target.closest("[data-compare]");
    if (tab) {
      const figure = tab.closest(".desk-figure");
      for (const btn of figure.querySelectorAll("[data-compare]")) btn.setAttribute("aria-pressed", String(btn === tab));
      for (const panel of figure.querySelectorAll("[data-series]")) panel.hidden = panel.dataset.series !== tab.dataset.compare;
      scheduleProgress();
      return;
    }
    if (event.target.closest(".term-close")) {
      dismissTerm();
      return;
    }
    const termButton = event.target.closest(".article-term");
    if (termButton) {
      const wrapper = termButton.parentElement;
      const sameTerm = activeTerm?.wrapper === wrapper;
      if (sameTerm && activeTerm.pinned) closeTerm();
      else showTerm(wrapper, true);
      return;
    }
    if (activeTerm && !activeTerm.wrapper.contains(event.target)) closeTerm();
    const save = event.target.closest("button[data-save]");
    if (save) {
      const token = save.dataset.save;
      if (indexed && token.startsWith("content:")) {
        const id = token.slice("content:".length);
        const saved = readContentSaves();
        if (saved.items.has(id)) saved.items.delete(id);
        else saved.items.add(id);
        if (writeContentSaves(saved)) {
          const active = saved.items.has(id);
          save.textContent = active ? "已收藏" : "收藏";
          save.setAttribute("aria-pressed", String(active));
        } else save.textContent = "当前浏览器无法保存";
        return;
      }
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
    const query = params();
    const fromDetail = query.has("story") || query.has("content");
    if (indexed && fromDetail && anchor.classList?.contains("skip-link")) {
      event.preventDefault();
      app.focus();
      return;
    }
    if (anchor.hasAttribute("data-back-feed")) {
      event.preventDefault();
      history.back();
      return;
    }
    const url = anchor.getAttribute("href");
    const fragment = fromDetail && articleFragment(url);
    if (fragment) {
      event.preventDefault();
      const target = indexed ? new URL(location.href) : url;
      if (indexed) target.hash = url;
      history.replaceState(history.state, "", target);
      renderedRoute = siteRoute();
      focusFragment(fragment);
      return;
    }
    if (indexed && validContentId(anchor.dataset?.contentId)) {
      event.preventDefault();
      retainPosition(anchor);
      const returnTo = fromDetail ? history.state?.contentReturn : feedQuery(query).toString();
      const state = {reader:true, contentReturn:returnTo, previousArticle:fromDetail};
      history.pushState(state, "", siteDestination(url));
      render({focus:"h1", scroll:true});
      return;
    }
    if (!url?.startsWith("?")) return;
    const fromRange = anchor.closest(".range-links");
    const [queryText, fragmentId] = url.split("#", 2);
    const toDetail = anchor.hasAttribute("data-open-story")
      || Boolean(indexed && legacyTarget(new URLSearchParams(queryText), fragmentId && "#" + fragmentId));
    if (!toDetail || !fromDetail) retainPosition(anchor);
    event.preventDefault();
    const state = toDetail && (history.state?.reader || !fromDetail) ? {reader: true} : {};
    if (indexed && trackingRoute(query) && trackingRoute(new URLSearchParams(queryText))
        && !anchor.closest(".masthead") && !anchor.classList.contains("back")) state.trackingReturn = true;
    if (indexed && toDetail) state.contentReturn = fromDetail ? history.state?.contentReturn : feedQuery(query).toString();
    if (toDetail && fromDetail && state.reader) history.replaceState(state, "", siteDestination(url));
    else history.pushState(state, "", siteDestination(url));
    const pointerNav = event.detail > 0 && anchor.closest(".masthead nav");
    const focus = pointerNav ? null : fromRange ? ".range-links [aria-current]" : "h1";
    render({focus, scroll: true});
  });
  app.addEventListener("pointerover", event => {
    if (event.pointerType !== "mouse") return;
    const wrapper = event.target.closest(".article-term-wrap");
    if (wrapper) showTerm(wrapper);
  });
  app.addEventListener("pointerout", event => {
    if (event.pointerType !== "mouse" || !activeTerm || activeTerm.pinned) return;
    const {wrapper} = activeTerm;
    if (wrapper.contains(event.target) && !wrapper.contains(event.relatedTarget)) {
      termCloseTimer = setTimeout(closeTerm, 160);
    }
  });
  app.addEventListener("focusout", event => {
    if (activeTerm?.pinned && activeTerm.wrapper.contains(event.target) && !activeTerm.wrapper.contains(event.relatedTarget)) closeTerm();
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && activeTerm) {
      if (activeTerm.pinned) dismissTerm();
      else closeTerm();
      event.preventDefault();
    }
  });
  app.addEventListener("click", event => {
    if (event.target.closest("button[data-retry-content]")) {
      render({focus: "h1"});
      return;
    }
    const toggle = event.target.closest(".filter-toggle");
    if (!toggle) return;
    const panel = app.querySelector("#edition-filters");
    filtersExpanded = panel.hidden;
    panel.hidden = !filtersExpanded;
    toggle.setAttribute("aria-expanded", String(filtersExpanded));
    toggle.querySelector('span').textContent = filterLabel(filtersExpanded);
  });
  function updateDatePlaceholder(input) {
    if (input.matches(".search-date-control input")) {
      input.parentElement.classList.toggle("is-empty", !input.value);
    }
  }
  let typing;
  app.addEventListener("input", event => {
    updateDatePlaceholder(event.target);
    if (!indexed || event.target.name !== "q" || event.isComposing || !event.target.closest("#history-search")) return;
    clearTimeout(typing);
    const input = event.target;
    const version = ++renderVersion;
    typing = setTimeout(async () => {
      if (!input.isConnected || version !== renderVersion) return;
      const query = feedQuery(params());
      query.delete("page");
      for (const name of ["q","from","to","area"]) {
        const value = input.form.elements.namedItem(name).value.trim();
        if (value) query.set(name,value); else query.delete(name);
      }
      if (query.get("area")!=="news") for (const key of filterFields) query.delete(key);
      history.replaceState({}, "", siteDestination("?"+query));
      renderedRoute = siteRoute();
      const panel = app.querySelector("#live-results");
      panel.innerHTML = '<p role="status">正在搜索…</p>';
      try {
        const data = searchHasCriteria(query) || searchArea(query) ? await loadUnifiedSearch(query) : null;
        if (version !== renderVersion) return;
        searchState = data;
        renderUnifiedSearch(query,true);
      } catch {
        if (version === renderVersion) panel.innerHTML = '<p role="alert">搜索暂时无法使用。<button data-retry-content>重试</button></p>';
      }
    },250);
  });
  app.addEventListener("change", event => {
    if (event.target.id === "tracking-channel") {
      const next = new URLSearchParams({view:"events",tab:"all"});
      if (event.target.value) next.set("channel",event.target.value);
      retainPosition();
      history.pushState({}, "", siteDestination("?"+next));
      render({focus:"#tracking-channel",scroll:true});
      return;
    }
    updateDatePlaceholder(event.target);
    if (event.target.id==="unread") {
      const next = params();
      if (event.target.checked) next.set("unread","1"); else next.delete("unread");
      history.replaceState({}, "", siteDestination("?"+next));
      render({focus:"#unread"});
      return;
    }
    if (!event.target.matches("#filters select")) return;
    const query = feedQuery(params());
    const {name, value} = event.target;
    query.delete("page");
    if (value) query.set(name, value);
    else query.delete(name);
    history.replaceState({}, "", siteDestination(`?${query}`));
    render({focus: `#filters select[name="${name}"]`});
  });
  app.addEventListener("submit", event => {
    if (event.target.id === "daily-date") {
      event.preventDefault();
      const day = selectDay(new FormData(event.target).get("day"));
      if (!day) return;
      history.pushState({}, "", siteDestination(`?${dailyQuery(day)}`));
      render({focus: "h1", scroll: true});
      return;
    }
    if (event.target.id === "history-search") {
      event.preventDefault();
      const query = feedQuery(params());
      query.delete("page");
      const values = new FormData(event.target);
      for (const name of ["q", "from", "to", "area"]) {
        const value = values.get(name)?.trim();
        if (value) query.set(name, value);
        else query.delete(name);
      }
      if (query.get("area") !== "news") for (const field of filterFields) query.delete(field);
      history.pushState({}, "", siteDestination(`?${query}`));
      render({focus: "h1", scroll: true});
      return;
    }
    if (event.target.id !== "date-jump") return;
    event.preventDefault();
    const value = selectDay(new FormData(event.target).get("day"));
    if (!value) return;
    history.pushState({}, "", siteDestination(`?${rangeQuery("date", value, true)}`));
    render({focus: "#date-jump button", scroll: true});
  });
  window.addEventListener("resize", () => {
    updateTopicPreview();
    positionTerm();
  });
  window.addEventListener("scroll", positionTerm, {passive: true});
  window.addEventListener("popstate", () => {
    if (siteRoute() !== renderedRoute) render({restore: true, focus: "h1", scroll: true});
  });
  render({restore: true});
}

function photoPriority(photo) {
  if (!photo?.url || !photo.credit || !photo.license) return 0;
  const label = photo.label || "";
  if (photo.kind === "editorial-illustration" && photo.alt) return 0.5;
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
      for (const field of ["details", "background", "why", "impactScope", "impact", "watch"]) {
        if (strings(update[field]).length) story[field] = [...new Set([...strings(story[field]), ...strings(update[field])])];
      }
      for (const [field, key] of [["sources", "url"], ["exhibits", "title"], ["glossary", "term"]]) {
        if (!Array.isArray(update[field])) continue;
        const current = Array.isArray(story[field]) ? story[field] : [];
        story[field] = [...new Map([...current, ...update[field]].filter(row => row?.[key]).map(row => [row[key], row])).values()];
      }
      for (const key of ["background", "why", "impactScope", "impact", "evidence"]) {
        const links = strings(update.contextSources?.[key]);
        if (links.length) {
          story.contextSources ||= {};
          story.contextSources[key] = [...new Set([...strings(story.contextSources[key]), ...links])];
        }
      }
      if (Array.isArray(update.sections) && update.sections.length) story.sections = update.sections;
      if (update.explainerImage && !story.explainerImage) story.explainerImage = update.explainerImage;
    }
  }
}
function reviseReports(data, ledger, prefix) {
  if (ledger?.schema !== "REPORT_CORRECTIONS_V1" || !Array.isArray(ledger.corrections)) return data;
  const reports = new Map(data.reports.map(report => [report.id, report]));
  const kind = prefix === "company" ? "company" : "voice";
  for (const correction of ledger.corrections) {
    const {reportId, section, field, index, previous, replacement} = correction;
    if (correction.kind !== kind || typeof previous !== "string" || typeof replacement !== "string") continue;
    const report = reports.get(reportId);
    const target = section === undefined ? report : report?.sections?.[section - 1];
    const container = field === "paragraphs" && Number.isInteger(index) ? target?.paragraphs
      : (section === undefined ? ["summary", "headline"] : ["title"]).includes(field) ? target : null;
    const key = field === "paragraphs" ? index : field;
    if (!container || ![previous, replacement].includes(container[key])) continue;
    container[key] = replacement;
    if (!target.corrections?.some(entry => entry.field === field && entry.index === index && entry.revisedAt === correction.revisedAt)) {
      (target.corrections ||= []).push(correction);
    }
  }
  return data;
}

async function getJson(path) {
  const response = await fetch(archiveOrigin ? new URL(path, archiveOrigin) : path, {cache: "no-cache", credentials: "same-origin"});
  if (!response.ok) throw new Error(response.status);
  return response.json();
}
function mergeArchive(archive, additions, editorial, corrections) {
  if (archive?.schema !== "NEWS_MIRROR_V8" || !Array.isArray(archive.editions) || !archive.editions.length) throw new Error("Incomplete archive");
  applyPhotoAdditions(archive, additions);
  for (const edition of archive.editions) {
    const suppressed = new Set(archive.suppressedCovers?.[edition.id]);
    for (const story of edition.stories) {
      if (suppressed.has(story.id)) delete story.photo;
    }
  }
  applyEditorialAdditions(archive, editorial);
  for (const correction of corrections) {
    const story = archive.editions.find(e => e.id === correction.edition)?.stories.find(s => s.id === correction.story);
    if (story && story.evidence === correction.previous && story.exhibits?.some(e => e.source?.url === correction.source)) {
      story.evidence = correction.replacement;
    }
  }
  return archive;
}
function calendarRoute(query) {
  return !query.has("story") && !query.has("topic") && !query.has("search") &&
    (["daily","archive"].includes(query.get("view")) || query.has("archive") ||
     query.has("edition") || query.has("issue") || query.get("r") === "date");
}
async function loadCalendarRoute(query) {
  const {schema,days} = await getJson("./archive/index.json");
  if (schema !== "GND_CALENDAR_V1" || !days?.length || !days.every(row =>
      /^\d{4}-\d{2}-\d{2}$/.test(row.day) && Array.isArray(row.editions))) throw Error("Invalid calendar");
  const latest = Math.max(...days[0].editions.map(e => readTime(e.publishedAt) ?? readTime(e.windowEnd)));
  const meta = {calendar:days, calendarLatest:latest};
  if (query.get("view")==="archive" || query.has("archive")) return {...meta, editions:[]};
  const id = query.get("edition") || query.get("issue");
  const day = id ? days.find(d => d.editions.some(e => e.id===id))?.day : query.get("day") || days[0].day;
  if (!days.some(row => row.day===day)) throw Error("Unknown day");
  const slice = await getJson("./archive/" + day.slice(0,7) + "/" + day.slice(8) + ".json");
  if (slice.day!==day || (id && !slice.editions.some(e=>e.id===id))) throw Error("Incomplete day");
  return Object.assign(mergeArchive(slice,slice.photoAdditions,slice.editorialAdditions,[]),meta);
}

async function loadArchive() {
  const [archive, additions, editorial, corrections] = await Promise.all([
    getJson("./news-data.json"),
    getJson("./news-photo-additions.json").catch(() => null),
    getJson("./news-editorial-additions.json").catch(() => null),
    fetch("./corrections.json").then(response => response.json())
  ]);
  return mergeArchive(archive, additions, editorial, corrections);
}
async function loadRecentArchive() {
  const recentUrl = document.querySelector?.("script[data-recent-src]")?.dataset.recentSrc || "./news-recent.json";
  const data = await getJson(recentUrl);
  if (!data?.topicCounts || typeof data.topicCounts !== "object") throw new Error("Incomplete recent news");
  return mergeArchive(data, data.photoAdditions, data.editorialAdditions, []);
}
async function loadNews() {
  try {
    const indexed = !archiveOrigin && document.querySelector?.("script[data-content-indexes]");
    if (indexed) {
      let base = document.querySelector("base");
      if (!base) {
        base = document.createElement("base");
        document.head.prepend(base);
      }
      base.href = new URL("./", indexed.src).href;
      startNews({editions: []}, loadArchive, true);
      return;
    }
    if (!archiveOrigin && document.querySelector?.("script[data-recent-src]") && !needsHistory(new URLSearchParams(location.search))) {
      const recent = await loadRecentArchive().catch(() => null);
      if (recent) {
        startNews(recent, loadArchive);
        return;
      }
    }
    startNews(await loadArchive());
  } catch {
    const app = document.getElementById("app");
    app.innerHTML = '<p class="empty" role="alert">新闻暂时无法读取。<button type="button">重新加载</button></p>';
    app.querySelector("button").addEventListener("click", loadNews, {once: true});
  }
}
function readingPreferences() {
  const root = document.documentElement;
  const theme = document.getElementById("theme");
  const header = document.querySelector(".masthead");
  const sizes = [16,18,21];
  let dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  let size = 18;
  try {
    const preference = localStorage.getItem("gnd.theme");
    if (preference) dark = preference === "dark";
    const value = Number(localStorage.getItem("gnd.textSize"));
    if (sizes.includes(value)) size = value;
  } catch {}
  function apply() {
    root.classList.toggle("dark",dark);
    root.style.setProperty("--reading-size",size+"px");
    theme.setAttribute("aria-pressed",String(dark));
    theme.setAttribute("aria-label",dark ? "切换浅色模式" : "切换深色模式");
  }
  apply();
  theme.onclick = () => {
    dark = !dark;
    apply();
    try { localStorage.setItem("gnd.theme",dark?"dark":"light"); } catch {}
  };
  document.addEventListener("click",event=>{
    if (event.target.id !== "text-size") return;
    size = sizes[(sizes.indexOf(size)+1)%sizes.length];
    apply();
    event.target.textContent = "Aa "+size;
    try { localStorage.setItem("gnd.textSize",String(size)); } catch {}
  });
  let y=0;
  window.addEventListener("scroll",()=>{
    const next = Math.max(0,Math.min(scrollY,document.documentElement.scrollHeight-innerHeight));
    if (next > 0 && Math.abs(next-y)<12) return;
    header.classList.toggle("hide-head",next>120 && next>y);
    y=next;
  },{passive:true});
}
if (document.querySelector?.(".masthead") && document.getElementById("theme")) readingPreferences();
watchImages(document.getElementById("app"));
const initialRoute = new URLSearchParams(location.search);
// Old dispatch links may include an article destination. Keep its original IDs.
if (initialRoute.get("view") === "wire") {
  initialRoute.delete("view");
  const query = initialRoute.toString() || "r=24h";
  history.replaceState(history.state, "", `?${query}`);
}
if (initialRoute.get("view") === "assets") {
  document.title = "重要资产价格 · 全球新闻动态";
  document.getElementById("nav-assets").setAttribute("aria-current", "page");
  const app = document.getElementById("app");
  app.innerHTML = '<p class="empty" role="status">正在打开行情面板…</p>';
  import(document.querySelector("script[data-assets-src]").dataset.assetsSrc)
    .then(module => module.startAssetBoard(app))
    .catch(() => {
      app.innerHTML = '<p class="empty" role="alert">行情面板暂时无法打开。<a href="./?view=assets">重新加载</a></p>';
    });
} else {
  loadNews();
}
