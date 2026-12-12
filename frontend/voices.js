const formatTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const time = value => formatTime.format(new Date(value));

const formatDay = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
});
function byDay(value) {
  const parts = Object.fromEntries(formatDay.formatToParts(new Date(value)).map(part => [part.type, part.value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}

const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const readableDay = new Intl.DateTimeFormat("zh-CN", {timeZone: "Asia/Shanghai", dateStyle: "long"});
const sectionNumber = (report, index) => report.sections[index]?.legacySection || index + 1;
const normalize = value => String(value ?? "").normalize("NFKC").toLowerCase().trim();
const pageSize = 12;

function publication(query) {
  return query.get("view") === "companies"
    ? {view: "companies", name: "全球公司", prefix: "company", schema: "GLOBAL_COMPANY_REPORTS_V1"}
    : {view: "voices", name: "全球声音", prefix: "voice", schema: "GLOBAL_VOICE_REPORTS_V1"};
}

function setting(query, field) {
  return query.get(publication(query).prefix + field);
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function link(text, url) {
  const anchor = node("a", text);
  anchor.href = url;
  return anchor;
}

function sourceLink({label, url}) {
  try {
    const destination = new URL(url);
    if (destination.protocol !== "https:" || destination.username || destination.password) return node("span", label);
    const anchor = link(label, destination.href);
    anchor.rel = "noopener noreferrer";
    anchor.target = "_blank";
    return anchor;
  } catch {
    return node("span", label);
  }
}

function archiveQuery(context) {
  const {view, prefix} = publication(context);
  const query = new URLSearchParams({view});
  for (const field of ["Day", "Query", "Page"]) {
    const value = setting(context, field);
    if (value) query.set(prefix + field, value);
  }
  return query;
}

function queryFor(report, context) {
  const query = archiveQuery(context);
  query.set(publication(context).prefix + "Issue", report.id);
  return query;
}

function reportLink(label, report, context, sectionIndex) {
  const fragment = sectionIndex === undefined ? "" : `#article-section-${sectionNumber(report, sectionIndex)}`;
  return link(label, `?${queryFor(report, context)}${fragment}`);
}

function searchReports(reports, context) {
  const day = setting(context, "Day");
  const keywords = normalize(setting(context, "Query")).split(/\s+/).filter(Boolean);
  return reports.flatMap(report => {
    if (day && byDay(report.windowEnd) !== day) return [];
    const intro = normalize([report.headline, report.summary].join(" "));
    const sections = report.sections.map(section => normalize([section.title, ...(section.searchTerms || []), ...section.paragraphs, section.trendContext?.text].join(" ")));
    const full = [intro, ...sections].join(" ");
    if (keywords.some(keyword => !full.includes(keyword))) return [];
    const matchingSections = sections.map((text, index) => ({text, index}))
      .filter(({text}) => !keywords.length || keywords.some(keyword => text.includes(keyword)))
      .map(({index}) => index);
    return [{report, matchingSections: matchingSections.length ? matchingSections : sections.map((_, index) => index)}];
  });
}

const voiceKinds = new Map([["statement", "公开发言"], ["trend", "地区热搜"], ["community", "社区讨论"], ["discussion", "社区讨论"]]);

function archiveStory(report, index, context, eager, independent) {
  const section = report.sections[index];
  const item = node("li", "", "voices-archive-story");
  const article = node("article", "", "digest-story");
  const copy = node("div", "", "voices-archive-copy digest-copy");
  const headline = node("h3");
  function storyLink(text) {
    if (!independent || !section.contentId) return reportLink(text, report, context, index);
    const anchor = link(text, "./articles/" + encodeURIComponent(section.contentId) + "/");
    anchor.dataset.contentId = section.contentId;
    return anchor;
  }
  const title = section.kind === "trend" ? section.title.replace(/^热搜[｜|]\s*/u, "") : section.title;
  const prefix = section.brief?.issuer && section.brief.issuer + "：";
  const anchor = storyLink(prefix && title.startsWith(prefix) ? title.slice(prefix.length) : title);
  if (typeof headlineText === "function") anchor.innerHTML = headlineText(section.shortTitle || anchor.textContent);
  anchor.setAttribute("aria-label", section.shortTitle || section.title);
  headline.append(anchor);
  const meta = node("div", "", "tagline");
  const kind = voiceKinds.get(section.kind);
  if (kind) meta.append(node("span", kind, "desk"));
  if (section.brief?.issuer) {
    meta.append(node("span", section.brief.issuer + " " + section.brief.ticker, "desk"));
  }
  if (section.sources?.[0]) meta.append(sourceLink(section.sources[0]));
  const background = section.trendContext?.sources?.[0];
  if (background && !section.summary) meta.append(sourceLink({...background, label: `背景 · ${background.label}`}));
  copy.append(meta, headline);
  const company = publication(context).view === "companies";
  const contextText = section.trendContext?.text;
  let summary = section.readingLead || (section.kind === "trend" && contextText
    ? contextText : (section.summary || contextText || section.paragraphs?.[0]));
  // Highlight only an explicit qualification in the source wording, never infer approval.
  const status = company && summary?.match(/[^。！？]*(?:尚需|尚待|仍需|并非获批|不是获批|不代表获批|有待批准|尚未获批)[^。！？]*[。！？]?$/u)?.[0];
  if (status && status.length <= 65) summary = summary.slice(0, -status.length);
  if (summary && summary !== title && (!company || section.importance !== "C" || status))
    copy.append(node("p", summary, "voices-archive-summary"));
  if (status && status.length <= 65) copy.append(node("p", status, "company-stage"));
  if (section.brief?.figures?.length) {
    const figures = node("dl", "", "company-figures");
    for (const [label, value] of section.brief.figures) {
      const pair = node("div");
      pair.append(node("dt", label), node("dd", value));
      figures.append(pair);
    }
    copy.append(figures);
  }
  article.append(copy);

  const sectionPhoto = imageUrl(section.photo) ? section.photo : null;
  const photo = sectionPhoto || (index === 0 && section.title.trim() === report.headline.trim() ? report.photo : null);
  const url = imageUrl(photo);
  if (url) {
    const anchor = storyLink("");
    anchor.className = "voices-archive-photo";
    anchor.setAttribute("aria-label", section.shortTitle || section.title);
    anchor.setAttribute("data-image-pending", "");
    const image = node("img", "", "thumb");
    image.alt = "";
    image.loading = eager ? "eager" : "lazy";
    image.decoding = "async";
    image.addEventListener("load", () => anchor.removeAttribute("data-image-pending"), {once: true});
    image.addEventListener("error", () => anchor.remove(), {once: true});
    anchor.append(image, node("span", mediaKind(photo), "media-caption media-kind"));
    article.append(anchor);
    const small = photo.variants?.find(v => v.width === 320 &&
      (hostedImage(v.url) || /^\/media\/thumbs\/[a-f0-9]{64}-320\.webp$/.test(v.url)));
    if (small) {
      image.sizes = "(max-width:740px) 104px, 168px";
      image.srcset = (hostedImage(small.url) ? small.url : localMedia(small.url)) + " 320w" + (photo.width > 320 ? ", " + url + " " + photo.width + "w" : "");
    }
    image.src = url;
  }
  item.append(article);
  return item;
}

function archiveItem({report, matchingSections}, context, firstReport, independent) {
  const item = node("li", "", "voices-archive-item");
  const meta = node("div", "", "voices-issue-meta");
  const stamp = node("time", clock.format(new Date(report.windowEnd)), "collection-time");
  stamp.dateTime = report.windowEnd;
  stamp.title = "本期截止时间（北京时间）";
  meta.append(node("span", readableDay.format(new Date(report.windowEnd)), "issue-date"),
    node("span", "截至"), stamp);
  if (report.recoveredAt) meta.append(node("span", "补档"));
  meta.append(reportLink("查看整期", report, context));
  const stories = node("ul", "", "voices-archive-stories");
  matchingSections.forEach((index, position) => {
    stories.append(archiveStory(report, index, context, firstReport && position < 2, independent));
  });
  item.append(meta, stories);
  return item;
}

function renderArchive(app, context, reports, independent, totals) {
  const column = publication(context);
  const results = searchReports(reports, context);
  const total = totals?.reports ?? results.length;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const page = Math.min(pages, Math.max(1, parseInt(setting(context, "Page"), 10) || 1));
  const view = node("div", "", "voices-archive " + column.view + "-list");
  const header = node("header", "", "section-head");
  header.append(node("h1", column.name));
  if (setting(context, "Day") || normalize(setting(context, "Query"))) {
    const clear = link("清除筛选", `?view=${column.view}`);
    clear.className = "reading-link";
    header.append(clear);
  }
  if (results.length) {
    const count = results.reduce((total, item) => total + item.matchingSections.length, 0);
    header.append(node("p", `${totals?.stories ?? count} 条 · ${total} 期`, "voices-archive-count range-caption"));
  }
  view.append(header);
  if (!results.length) {
    view.append(node("p", reports.length ? "没有符合筛选条件的综述。" : "首篇综述正在准备中。", "empty"));
  }
  const groups = new Map();
  const pageReports = results.slice((page - 1) * pageSize, page * pageSize);
  for (const [position, item] of pageReports.entries()) {
    const day = byDay(item.report.windowEnd);
    if (!groups.has(day)) {
      const group = node("section", "", "voices-archive-day");
      const list = node("ol", "", "voices-archive-list");
      group.append(node("h2", readableDay.format(new Date(item.report.windowEnd))), list);
      view.append(group);
      groups.set(day, list);
    }
    groups.get(day).append(archiveItem(item, context, position === 0, independent));
  }
  if (pages > 1) {
    const nav = node("nav", "", "voices-report-nav");
    nav.setAttribute("aria-label", column.name + "归档分页");
    const pageLink = (label, number) => {
      const query = archiveQuery(context);
      query.delete(column.prefix + "Page");
      if (number > 1) query.set(column.prefix + "Page", String(number));
      return link(label, `?${query}`);
    };
    if (page > 1) nav.append(pageLink("上一页", page - 1));
    nav.append(node("span", `第 ${page} / ${pages} 页`));
    if (page < pages) nav.append(pageLink("下一页", page + 1));
    view.append(nav);
  }
  app.replaceChildren(view);
}

function localMedia(path) {
  return (typeof routedImage === "function" && routedImage(path)) || "." + path;
}

function hostedImage(path) {
  const base = document.documentElement?.dataset.imageBase;
  return base && path?.startsWith(base) && /^[a-f0-9]{64}\.(webp|png|jpe?g)$/i.test(path.slice(base.length));
}

function imageUrl(photo) {
  if (!photo?.alt || !photo.credit || !photo.license) return "";
  if (hostedImage(photo.url)) return photo.url;
  if (/^\/media\/[0-9a-f]{64}\.(webp|png|jpe?g)$/i.test(photo.url)) return localMedia(photo.url);
  try {
    const url = new URL(photo.url);
    if (photo.kind === "reference-photo" && url.protocol === "https:" && url.host === "thumb.wikimedia.org" &&
        /^\/wikipedia\/commons\/thumb\//u.test(url.pathname) && !url.username && !url.password) return url.href;
  } catch { /* An unpublished image may have no URL yet. */ }
  return "";
}

function mediaKind(photo) {
  if (photo.kind === "editorial-illustration") return "AI 插画";
  if (photo.kind === "event-photo") return "现场照片";
  return "资料图";
}

function cover(photo, section = false) {
  const url = imageUrl(photo);
  if (!url) return null;
  const figure = node("figure", "", section ? "voices-cover voices-section-photo" : "voices-cover");
  const image = node("img");
  image.src = url;
  image.alt = photo.alt;
  image.loading = section ? "lazy" : "eager";
  image.decoding = "async";
  if ([photo.width, photo.height].every(value => Number.isInteger(value) && value > 0)) {
    image.width = photo.width;
    image.height = photo.height;
  }
  image.addEventListener("error", () => { figure.hidden = true; }, {once: true});

  const type = mediaKind(photo);
  const description = (photo.label || photo.alt).replace(
    /^(?:AI\s*(?:主题)?插画|现场照片|资料[照图])\s*(?:[·：:]\s*|$)/u, "");
  const caption = node("figcaption", "", "media-caption");
  caption.append(node("span", type, "media-kind"),
    document.createTextNode(description ? ` · ${description} · ` : " · "),
    sourceLink({label: photo.credit, url: photo.creditUrl}), document.createTextNode(" · "),
    sourceLink({label: photo.license, url: photo.licenseUrl}));
  figure.append(image, caption);
  return figure;
}

function correctionNote(corrections) {
  if (!corrections?.length) return null;
  const note = node("details", "", "revision-note");
  const latest = corrections.map(entry => entry.revisedAt).sort().at(-1);
  const date = latest && Number.isFinite(Date.parse(latest)) ? `（${readableDay.format(new Date(latest))}）` : "";
  note.append(node("summary", `更正说明${date}`));
  for (const entry of corrections) {
    const reason = node("p", entry.reason);
    for (const [index, url] of (entry.sources || []).entries()) {
      reason.append(" ", sourceLink({label: `依据 ${index + 1}`, url}));
    }
    note.append(reason);
  }
  return note;
}

function reportSummary(report) {
  const summary = report.summary || "";
  const workflowSentence = /^(?:本期|本时段)(?:检查了|检索了|查阅了|回查了|核对了|抓取了|采集了|筛查了)[^。！？]*[。！？]?\s*/u;
  return summary.replace(workflowSentence, "").trim();
}

function sectionContent(section, report, context, index, paragraph, independent) {
  const block = node("section", "", "voices-section");
  const duplicatesHeadline = index === 0 && section.title.trim() === report.headline.trim();
  const heading = duplicatesHeadline ? block : node("h2", independent ? "" : section.title);
  heading.id = `article-section-${sectionNumber(report, index)}`;
  heading.tabIndex = -1;
  if (independent) {
    const article = reportLink(duplicatesHeadline ? "阅读单篇" : section.title, report, context, index);
    if (duplicatesHeadline) article.className = "reading-link voice-single-link";
    heading.append(article);
  }
  if (!duplicatesHeadline) block.append(heading);
  if (section.companies?.length) {
    const companies = paragraph(section.companies.map(company => company.term).join("、"));
    companies.className = "company-names";
    companies.prepend(document.createTextNode("涉及公司　"));
    block.append(companies);
  }
  const photo = cover(section.photo, true);
  if (photo) block.append(photo);
  block.append(...section.paragraphs.map(paragraph));
  if (section.trendContext) {
    const explanation = paragraph(section.trendContext.text);
    for (const source of section.trendContext.sources) explanation.append(" ", sourceLink(source));
    block.append(explanation);
  }
  const references = node("div", "", "voices-references");
  for (const related of section.relatedNews) {
    const query = queryFor(report, context);
    query.set("issue", related.edition);
    query.set("story", related.story);
    const anchor = link("全球新闻报道", `?${query}`);
    anchor.dataset.openStory = "";
    references.append(anchor);
  }
  for (const source of section.sources) references.append(sourceLink(source));
  for (const company of section.companies || []) {
    references.append(sourceLink({label: company.term + "公司资料", url: company.url}));
  }
  if (references.childElementCount) block.append(references);
  const revisions = correctionNote(section.corrections);
  if (revisions) block.append(revisions);
  return block;
}

export function renderVoices(app, query, data, createTextRenderer, bookmark, independent = false) {
  const column = publication(query);
  if (data.schema !== column.schema || !Array.isArray(data.reports)) throw new Error("Incomplete voices reports");
  const reports = data.reports;
  const index = reports.findIndex(report => report.id === setting(query, "Issue"));
  if (index === -1) {
    renderArchive(app, query, reports.filter(report => report.sections.length), independent, data.totals);
    return;
  }
  const report = reports[index];
  const article = node("article", "", "article voices-report");
  const back = link("返回" + column.name + "归档", `?${archiveQuery(query)}`);
  back.className = "back";
  article.append(back);
  const desk = node("p", column.name, "desk");
  const period = node("p", `${time(report.windowStart)} 至 ${time(report.windowEnd)}（北京时间）`, "range-caption");
  const header = node("header", "", "voices-report-head");
  const state = bookmark(column.view, report.id);
  const save = node("button", state.saved ? "已收藏" : "收藏", "save-story");
  save.type = "button";
  save.dataset.save = state.key;
  save.setAttribute("aria-pressed", String(state.saved));
  const meta = node("div", "", "report-byline");
  meta.append(period, save);
  if (report.recoveredAt) period.append(" · 补档");
  header.append(desk, node("h1", report.headline), meta);
  article.append(header);
  const summary = reportSummary(report);
  const duplicateSummary = summary === report.sections[0]?.paragraphs[0];
  if (summary && !duplicateSummary) article.append(node("p", summary, "dek"));
  const photo = cover(report.photo);
  if (photo) article.append(photo);

  const body = node("div", "", "body");
  const renderText = createTextRenderer(report);
  const paragraph = text => {
    const element = node("p");
    element.innerHTML = renderText(text);
    return element;
  };
  report.sections.forEach((section, index) => body.append(sectionContent(section, report, query, index, paragraph, independent)));
  article.append(body);

  const revisions = correctionNote(report.corrections);
  if (revisions) article.append(revisions);
  const nav = node("nav", "", "voices-report-nav");
  nav.setAttribute("aria-label", "查看其他期次");
  if (reports[index + 1]) nav.append(reportLink("上一期", reports[index + 1], query));
  if (reports[index - 1]) nav.append(reportLink("下一期", reports[index - 1], query));
  if (index > 1) nav.append(reportLink("回到最新一期", reports[0], query));
  if (nav.childElementCount) article.append(nav);
  app.replaceChildren(article);
}
