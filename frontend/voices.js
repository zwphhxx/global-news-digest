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
      .filter(({text}) => !keywords.length || keywords.some(keyword => text.includes(keyword)));
    return [{report, matchingSections}];
  });
}

function filterForm(context) {
  const column = publication(context);
  const form = node("form", "", "search-form voices-filter");
  form.id = "voices-filter";
  form.method = "get";
  const view = node("input");
  view.type = "hidden";
  view.name = "view";
  view.value = column.view;
  const date = node("input");
  date.type = "date";
  date.name = column.prefix + "Day";
  date.value = setting(context, "Day") || "";
  const keyword = node("input");
  keyword.type = "search";
  keyword.name = column.prefix + "Query";
  keyword.value = setting(context, "Query") || "";
  keyword.placeholder = column.view === "companies" ? "公司名、股票代码或事件" : "标题、摘要或正文";
  keyword.maxLength = 160;
  const dateField = node("label", "日期（北京时间）", "search-field");
  const keywordField = node("label", "内容关键词", "search-field search-keyword");
  const dateControl = node("span", "", date.value ? "search-date-control" : "search-date-control is-empty");
  const allDates = node("span", "全部日期", "search-date-placeholder");
  allDates.setAttribute("aria-hidden", "true");
  dateControl.append(date, allDates);
  dateField.append(dateControl);
  keywordField.append(keyword);
  const submit = node("button", "筛选");
  submit.type = "submit";
  const actions = node("div", "", "search-actions");
  actions.append(submit);
  if (date.value || keyword.value) actions.append(link("清除筛选", `?view=${column.view}`));
  form.append(view, keywordField, dateField, actions);
  return form;
}

function archiveItem({report, matchingSections}, context) {
  const item = node("li", "", "voices-archive-item");
  const stamp = node("time", clock.format(new Date(report.windowEnd)), "voices-archive-time");
  stamp.dateTime = report.windowEnd;
  const copy = node("div", "", "voices-archive-copy");
  const title = node("h3");
  title.append(reportLink(report.headline, report, context));
  copy.append(title);
  if (report.recoveredAt) copy.append(node("p", "补档", "voices-coverage"));
  const topicsToShow = matchingSections.filter(({index}) => index !== 0 || report.sections[0].title.trim() !== report.headline.trim());
  if (topicsToShow.length) {
    const topics = node("ul", "", "voices-archive-topics");
    for (const {index} of topicsToShow) {
      const row = node("li");
      row.append(reportLink(report.sections[index].title, report, context, index));
      topics.append(row);
    }
    copy.append(topics);
  }
  item.append(stamp, copy);
  const image = archiveImage(report, matchingSections, context);
  if (image) item.append(image);
  return item;
}

function archiveImage(report, matchingSections, context) {
  const coverUrl = normalize(setting(context, "Query")) ? "" : imageUrl(report.photo);
  const section = coverUrl ? undefined : matchingSections.find(({index}) => imageUrl(report.sections[index].photo));
  const photo = section ? report.sections[section.index].photo : report.photo;
  const url = coverUrl || (section && imageUrl(photo));
  if (!url) return null;
  const label = section ? report.sections[section.index].title : report.headline;
  const anchor = reportLink("", report, context, section?.index);
  anchor.className = "voices-archive-photo";
  anchor.setAttribute("aria-label", label);
  const image = node("img", "", "thumb");
  image.src = url;
  image.alt = photo.alt;
  image.loading = "lazy";
  image.decoding = "async";
  image.addEventListener("error", () => anchor.remove(), {once: true});
  anchor.append(image, node("span", mediaKind(photo), "media-caption media-kind"));
  return anchor;
}

function renderArchive(app, context, reports) {
  const column = publication(context);
  const results = searchReports(reports, context);
  const pages = Math.max(1, Math.ceil(results.length / pageSize));
  const page = Math.min(pages, Math.max(1, parseInt(setting(context, "Page"), 10) || 1));
  const view = node("div", "", "voices-archive");
  const header = node("header", "", "section-head");
  header.append(node("h1", column.name), filterForm(context));
  view.append(header);
  if (!results.length) {
    view.append(node("p", reports.length ? "没有符合筛选条件的综述。" : "首篇综述正在准备中。", "empty"));
  } else {
    view.append(node("p", `${results.length} 期`, "voices-archive-count range-caption"));
  }
  const groups = new Map();
  for (const item of results.slice((page - 1) * pageSize, page * pageSize)) {
    const day = byDay(item.report.windowEnd);
    if (!groups.has(day)) {
      const group = node("section", "", "voices-archive-day");
      const list = node("ol", "", "voices-archive-list");
      group.append(node("h2", readableDay.format(new Date(item.report.windowEnd))), list);
      view.append(group);
      groups.set(day, list);
    }
    groups.get(day).append(archiveItem(item, context));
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

function imageUrl(photo) {
  if (!photo?.alt || !photo.credit || !photo.license) return "";
  if (/^\/media\/[0-9a-f]{64}\.(webp|png|jpe?g)$/i.test(photo.url)) return "." + photo.url;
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
    renderArchive(app, query, reports);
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
