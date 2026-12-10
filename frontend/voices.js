"use strict";

const byId = id => document.getElementById(id);
const shortDate = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const formatTime = value => shortDate.format(new Date(value));
const newest = (a, b) => Date.parse(b.time) - Date.parse(a.time);

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function sourceLink(label, url) {
  try {
    const destination = new URL(url);
    if (destination.protocol !== "https:" || destination.username || destination.password) return node("span", label);
    const link = node("a", label);
    link.href = destination.href;
    link.rel = "noopener noreferrer";
    link.target = "_blank";
    return link;
  } catch {
    return node("span", label);
  }
}

function rangeItems(sources, section, hours) {
  const cutoff = Date.now() - hours * 3600_000;
  const unique = new Map();
  for (const source of sources.filter(row => row.section === section)) {
    for (const item of source.items) {
      if (item.titleZh && Date.parse(item.time) >= cutoff) unique.set(item.id, item);
    }
  }
  return [...unique.values()].sort(newest);
}

function combineTrends(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = row.topicKey || row.titleZh;
    if (!groups.has(key)) groups.set(key, {...row, regions: [], references: []});
    const topic = groups.get(key);
    topic.regions.push({name: row.region, traffic: row.traffic, url: row.url});
    for (const reference of row.related) {
      if (!topic.references.some(value => value.url === reference.url)) topic.references.push(reference);
    }
  }
  const sorted = [...groups.values()].sort((a, b) => b.regions.length - a.regions.length || newest(a, b));
  const represented = new Set();
  const first = [];
  const remaining = [];
  for (const topic of sorted) {
    if (topic.regions.every(region => represented.has(region.name))) {
      remaining.push(topic);
    } else {
      first.push(topic);
      for (const region of topic.regions) represented.add(region.name);
    }
  }
  return [...first, ...remaining];
}

function notes(item) {
  if (item.kind === "地区搜索趋势") {
    return item.regions.map(region => region.traffic ? `${region.name}约 ${region.traffic} 次搜索` : region.name).join("、");
  }
  if (item.kind === "社区讨论") return `社区热度 · ${item.comments} 条评论，${item.score} 分`;
  return "";
}

function linksFor(item) {
  const links = [{title: item.kind === "社区讨论" ? "查看原讨论" : "查看原文", url: item.url}];
  if (item.regions) {
    links[0].title = `查看${item.regions[0].name}热榜`;
    links.push(...item.regions.slice(1).map(region => ({title: `查看${region.name}热榜`, url: region.url})));
    links.push(...item.references.slice(0, 3).map((reference, i) => ({title: `相关报道 ${i + 1}`, url: reference.url})));
  }
  const list = node("ul");
  for (const link of links) {
    const row = node("li");
    row.append(sourceLink(link.title, link.url));
    list.append(row);
  }
  return list;
}

function entry(item) {
  const article = node("article", "", "entry");
  const meta = node("div", "", "meta");
  const timestamp = node("time", item.day ? item.day : formatTime(item.time));
  timestamp.dateTime = item.day || item.time;
  meta.append(node("span", item.kind === "官方原文" ? "官方表态" : item.kind, "kind"), timestamp);
  const heading = node("h3", item.titleZh);
  article.append(meta, heading);
  if (item.summaryZh) article.append(node("p", item.summaryZh, "chinese-summary"));
  const annotation = notes(item);
  if (annotation) article.append(node("p", annotation, "metrics"));
  if (item.regions) {
    const details = node("details", "", "entry-sources");
    details.append(node("summary", "来源 · Google Trends 与相关报道"), linksFor(item));
    article.append(details);
  } else {
    const source = node("p", "", "entry-sources");
    source.append(sourceLink(`来源 · ${item.source} · ${item.kind === "社区讨论" ? "原讨论" : "原文"}`, item.url));
    article.append(source);
  }
  return article;
}

function fill(id, values) {
  const visible = values.slice(0, 5).map(entry);
  if (values.length > visible.length) {
    const more = node("details", "", "more");
    more.append(node("summary", `展开其余 ${values.length - visible.length} 条`), ...values.slice(5).map(entry));
    visible.push(more);
  }
  byId(id).replaceChildren(...(visible.length ? visible : [node("p", "这个时间范围内暂无可显示的条目。", "empty")]));
}

function render(data) {
  const sources = Object.values(data.sources);
  const hours = Number(document.querySelector("input[name='range']:checked").value);
  const statements = rangeItems(sources, "voices", hours);
  const topics = rangeItems(sources, "topics", hours);
  const discussions = topics.filter(row => row.kind === "社区讨论").sort((a, b) => b.comments - a.comments || newest(a, b));
  const trends = combineTrends(topics.filter(row => row.kind === "地区搜索趋势"));
  const regions = new Set(trends.flatMap(row => row.regions.map(region => region.name)));
  const community = statements.filter(row => row.kind === "本人公开帖").length;
  const institutions = [...new Set(statements.filter(row => row.kind === "官方原文").map(row => row.source))];
  const leading = trends.slice(0, 2).map(item => `${item.titleZh}（${item.regions.map(region => region.name).join("、")}）`);
  const newestSources = institutions.length ? `最近的官方原文来自${institutions.join("、")}。` : "";
  const leadingText = leading.length ? `受关注的议题包括${leading.join("、")}。` : "";
  byId("statements-brief").textContent = `近 ${hours} 小时收录 ${statements.length - community} 条官方原文、${community} 条本人公开帖。${newestSources}`;
  byId("topics-brief").textContent = `${regions.size} 个地区有 ${trends.length} 个搜索议题，收录 ${discussions.length} 个社区讨论串。${leadingText}`;
  const list = [];
  for (let i = 0; i < Math.max(Math.min(trends.length, 8), Math.min(discussions.length, 8)); i++) {
    if (trends[i]) list.push(trends[i]);
    if (discussions[i]) list.push(discussions[i]);
  }
  fill("statements-feed", statements.slice(0, 16));
  fill("topics-feed", list);
}

async function start() {
  try {
    const response = await fetch("./voices-data.json", {cache: "no-cache"});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (data.schema !== "GLOBAL_VOICES_V1") throw new Error("Unexpected data");
    const sources = Object.values(data.sources);
    const errors = sources.filter(row => row.status === "unavailable").length;
    const updated = `最近核对 ${formatTime(data.checkedAt)}（北京时间）`;
    const pending = sources.flatMap(row => row.items).filter(item => !item.titleZh).length;
    byId("refreshed").textContent = [
      updated, errors ? `${errors} 个来源暂未更新` : "", pending ? `${pending} 条待中文整理` : "",
    ].filter(Boolean).join(" · ");
    byId("source-list").replaceChildren(...sources.map(source => node("li",
      `${source.name} · ${source.status === "ok" ? "最近拉取" : "暂未更新，最后可用记录"} ${source.updatedAt ? formatTime(source.updatedAt) : "暂无"}`
    )));
    document.querySelector("fieldset").addEventListener("change", () => render(data));
    render(data);
  } catch {
    byId("refreshed").textContent = "暂时无法读取全球声音，请刷新重试。";
  }
}

start();
