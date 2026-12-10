"use strict";

const byId = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const shortDate = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const formatTime = value => shortDate.format(new Date(value));

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function link(label, url) {
  const anchor = node("a", label);
  anchor.href = url;
  return anchor;
}

function sourceLink(label, url) {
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

function range() {
  return document.querySelector("input[name='range']:checked").value;
}

function topicUrl(id, hours) {
  const query = new URLSearchParams({topic: id, hours});
  return `./voices.html?${query}`;
}

function newsUrl(item) {
  const query = new URLSearchParams({r: "24h", issue: item.edition, story: item.story});
  return `./?${query}`;
}

function dateMeta(item) {
  const meta = node("div", "", "meta");
  const timestamp = node("time", item.day || formatTime(item.time));
  timestamp.dateTime = item.day || item.time;
  meta.append(node("span", item.kind, "kind"), timestamp);
  if (item.signals > 1) meta.append(node("span", `汇总 ${item.signals} 条线索`));
  return meta;
}

function card(item) {
  const article = node("article", "", "entry");
  const heading = node("h3");
  heading.append(link(item.title, topicUrl(item.id, range())));
  article.append(dateMeta(item), heading, node("p", item.summary, "chinese-summary"));
  if (item.relatedNews.length) {
    const related = node("p", "", "entry-sources");
    related.append(link("查看相关新闻", newsUrl(item.relatedNews[0])));
    article.append(related);
  }
  return article;
}

function fill(id, values) {
  const visible = values.slice(0, 5).map(card);
  if (values.length > visible.length) {
    const more = node("details", "", "more");
    more.append(node("summary", `展开其余 ${values.length - visible.length} 篇`), ...values.slice(5).map(card));
    visible.push(more);
  }
  byId(id).replaceChildren(...(visible.length ? visible : [node("p", "这个时间范围内暂无主题文章。", "empty")]));
}

function render(data) {
  const hours = Number(range());
  const cutoff = Date.now() - hours * 3600_000;
  const recent = data.articles.filter(item => Date.parse(item.time) >= cutoff);
  const statements = recent.filter(item => item.section === "voices");
  const topics = recent.filter(item => item.section === "topics");
  byId("statements-brief").textContent = `过去 ${hours} 小时整理了 ${statements.length} 篇表态主题文章。`;
  byId("topics-brief").textContent = `过去 ${hours} 小时整理了 ${topics.length} 篇热点主题文章。`;
  fill("statements-feed", statements);
  fill("topics-feed", topics);
}

function referenceList(name, values, renderLink) {
  const section = node("section", "", "article-block");
  section.append(node("h2", name));
  const list = node("ul");
  for (const value of values) {
    const row = node("li");
    row.append(renderLink(value));
    list.append(row);
  }
  section.append(list);
  return section;
}

function renderTopic(data, id) {
  const article = byId("topic-article");
  const item = data.articles.find(row => row.id === id || row.aliases.includes(id));
  byId("voices-feed").hidden = true;
  article.hidden = false;
  article.append(link("返回全球声音", `./voices.html?hours=${range()}`));
  if (!item) {
    article.append(node("p", "该主题已超出当前汇总范围。", "empty"));
    return;
  }
  document.title = `${item.title} · 全球声音`;
  article.append(node("h1", item.title), dateMeta(item));
  if (!item.paragraphs.length) article.append(node("p", item.summary, "article-lead"));
  for (const paragraph of item.paragraphs) {
    const section = node("section", "", "article-block");
    section.append(node("h2", paragraph.label), node("p", paragraph.text));
    article.append(section);
  }
  if (item.relatedNews.length) {
    article.append(referenceList("相关新闻", item.relatedNews, value => link(value.title, newsUrl(value))));
  }
  article.append(referenceList("来源", item.sources, value => sourceLink(value.label, value.url)));
}

async function start() {
  try {
    const response = await fetch("./voices-topics.json", {cache: "no-cache"});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (data.schema !== "GLOBAL_VOICE_ARTICLES_V1") throw new Error("Unexpected data");
    if (params.get("hours") === "48") document.querySelector("input[value='48']").checked = true;
    if (params.has("topic")) {
      renderTopic(data, params.get("topic"));
      return;
    }
    const errors = data.sources.filter(row => row.status === "unavailable").length;
    byId("refreshed").textContent = [
      `最近核对 ${formatTime(data.checkedAt)}（北京时间）`,
      errors ? `${errors} 个来源暂未更新` : "",
      data.pending ? `${data.pending} 条待中文整理` : "",
    ].filter(Boolean).join(" · ");
    byId("source-list").replaceChildren(...data.sources.map(source => node("li",
      `${source.name} · ${source.status === "ok" ? "最近拉取" : "最后成功拉取"} ${source.updatedAt ? formatTime(source.updatedAt) : "暂无"}`
    )));
    document.querySelector("fieldset").addEventListener("change", () => render(data));
    render(data);
  } catch {
    byId("refreshed").textContent = "暂时无法读取全球声音，请刷新重试。";
  }
}

start();
