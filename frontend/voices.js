const formatTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const time = value => formatTime.format(new Date(value));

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

function queryFor(report) {
  return new URLSearchParams({view: "voices", voiceIssue: report.id});
}

function reportLink(label, report) {
  return link(label, `?${queryFor(report)}`);
}

function cover(photo) {
  if (!photo || !/^\/media\/[0-9a-f]{64}\.(webp|png|jpe?g)$/i.test(photo.url)) return null;
  const figure = node("figure", "", "voices-cover");
  const image = node("img");
  image.src = "." + photo.url;
  image.alt = photo.alt;
  image.decoding = "async";
  const type = photo.kind === "editorial-illustration" ? "AI 主题插画" : photo.kind === "event-photo" ? "现场照片" : "资料照";
  const caption = node("figcaption");
  caption.append(document.createTextNode(`${type} · ${photo.label || photo.alt} · `),
    sourceLink({label: photo.credit, url: photo.creditUrl}), document.createTextNode(" · "),
    sourceLink({label: photo.license, url: photo.licenseUrl}));
  figure.append(image, caption);
  return figure;
}

function sectionContent(section, report) {
  const block = node("section", "", "voices-section");
  block.append(node("h2", section.title), ...section.paragraphs.map(text => node("p", text)));
  const references = node("div", "", "voices-references");
  for (const related of section.relatedNews) {
    const query = queryFor(report);
    query.set("issue", related.edition);
    query.set("story", related.story);
    const anchor = link("全球新闻报道", `?${query}`);
    anchor.dataset.openStory = "";
    references.append(anchor);
  }
  for (const source of section.sources) references.append(sourceLink(source));
  if (references.childElementCount) block.append(references);
  return block;
}

export function renderVoices(app, query, data) {
  if (data.schema !== "GLOBAL_VOICE_REPORTS_V1" || !Array.isArray(data.reports)) throw new Error("Incomplete voices reports");
  const reports = data.reports;
  const index = Math.max(0, reports.findIndex(report => report.id === query.get("voiceIssue")));
  const report = reports[index];
  const article = node("article", "", "article voices-report");
  const desk = node("p", "全球声音", "desk");
  if (!report) {
    article.append(node("h1", "全球声音"), node("p", "首篇每小时综述正在准备中。", "empty"));
    app.replaceChildren(article);
    return;
  }
  const period = node("p", `${time(report.windowStart)} 至 ${time(report.windowEnd)}（北京时间）`, "range-caption");
  const header = node("header", "", "voices-report-head");
  header.append(desk, node("h1", report.headline), period);
  article.append(header, node("p", report.summary, "dek"));
  const photo = cover(report.photo);
  if (photo) article.append(photo);

  const body = node("div", "", "body");
  for (const section of report.sections) body.append(sectionContent(section, report));
  article.append(body);

  const {statements, trends, discussions, sourcesRead, sourcesTotal, unavailable} = report.coverage;
  const note = node("p", `本期查阅 ${sourcesRead}/${sourcesTotal} 个入口，新线索包括 ${statements} 条公开发言、${trends} 条地区热搜、${discussions} 条社区讨论。`, "voices-coverage");
  if (unavailable.length) note.append(document.createTextNode(` 本期暂未读到 ${unavailable.join("、")}。`));
  article.append(note);
  const nav = node("nav", "", "voices-report-nav");
  nav.setAttribute("aria-label", "查看其他期次");
  if (reports[index + 1]) nav.append(reportLink("上一期", reports[index + 1]));
  if (reports[index - 1]) nav.append(reportLink("下一期", reports[index - 1]));
  if (index > 1) nav.append(reportLink("回到最新一期", reports[0]));
  if (nav.childElementCount) article.append(nav);
  app.replaceChildren(article);
}
