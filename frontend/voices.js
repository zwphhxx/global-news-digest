const lanes = [
  {id: "statements", label: "人物与机构表态", matches: item => item.section === "voices"},
  {id: "search", label: "各地热搜", matches: item => item.kind === "搜索趋势"},
  {id: "community", label: "社区讨论", matches: item => item.kind === "社区讨论"},
];
const modes = [{id: "featured", label: "精选"}, ...lanes];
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

function voicesUrl(view, hours, topic) {
  const query = new URLSearchParams({view: "voices", voiceView: view, hours});
  if (topic) query.set("voiceTopic", topic);
  return `?${query}`;
}

function dateMeta(item) {
  const meta = node("div", "", "tagline voice-meta");
  const timestamp = node("time", item.day || formatTime(item.time));
  timestamp.dateTime = item.day || item.time;
  meta.append(node("span", item.kind, "desk"), timestamp);
  if (item.signals > 1) meta.append(node("span", `${item.signals} 条线索`));
  return meta;
}

function picture(photo, variant) {
  if (!photo || !/^\/media\/[0-9a-f]{64}\.(webp|png|jpe?g)$/i.test(photo.url)) return null;
  const figure = node("figure", "", `voice-photo voice-photo--${variant}`);
  const image = node("img");
  image.src = "." + photo.url;
  image.alt = photo.alt;
  image.loading = variant === "lead" ? "eager" : "lazy";
  image.decoding = "async";
  figure.append(image);
  return figure;
}

function referenceList(name, values, renderLink) {
  const section = node("section", "", "voice-references");
  section.append(node("h4", name));
  const list = node("ul");
  for (const value of values) {
    const row = node("li");
    row.append(renderLink(value));
    list.append(row);
  }
  section.append(list);
  return section;
}

function detail(item, state) {
  const panel = node("div", "", "voice-detail");
  if (!item.paragraphs.length) panel.append(node("p", item.summary));
  for (const paragraph of item.paragraphs) {
    const section = node("section");
    section.append(node("h4", paragraph.label), node("p", paragraph.text));
    panel.append(section);
  }
  if (item.relatedNews.length) {
    panel.append(referenceList("相关新闻", item.relatedNews, value => {
      const query = new URLSearchParams(voicesUrl(state.mode.id, state.hours, item.id).slice(1));
      query.set("issue", value.edition);
      query.set("story", value.story);
      const anchor = link(value.title, `?${query}`);
      anchor.dataset.openStory = "";
      return anchor;
    }));
  }
  panel.append(referenceList("来源", item.sources, value => sourceLink(value.label, value.url)));
  const photo = item.photo;
  if (photo) {
    const credit = node("p", "", "voice-credit");
    const description = photo.kind === "editorial-illustration" ? "AI 主题插画" :
      photo.kind === "event-photo" ? "现场照片" : "资料照";
    credit.append(document.createTextNode(`${description} · ${photo.label || photo.alt} · `),
      sourceLink(photo.credit, photo.creditUrl), document.createTextNode(" · "), sourceLink(photo.license, photo.licenseUrl));
    panel.append(credit);
  }
  return panel;
}

function card(item, state, variant = "row") {
  const article = node("article", "", `voice-card voice-card--${variant}`);
  const image = picture(item.photo, variant);
  if (image) {
    article.classList.add("voice-card--pictured");
    article.append(image);
  }
  const copy = node("div", "", "voice-card-copy");
  const disclosure = node("details", "", "voice-disclosure");
  disclosure.open = state.topic === item.id || item.aliases.includes(state.topic);
  if (disclosure.open) article.dataset.voiceFocused = "";
  const summary = node("summary", "", "voice-headline");
  summary.append(node("h3", item.title));
  disclosure.append(summary, detail(item, state));
  copy.append(dateMeta(item), disclosure, node("p", item.summary, "voice-teaser"));
  article.append(copy);
  return article;
}

function laneSection(lane, items, state, preview = false) {
  const section = node("section", "", preview ? "voice-lane" : "voice-lane voice-lane--full");
  const heading = node("header", "", "voice-lane-head");
  heading.append(node("h2", lane.label));
  if (preview) heading.append(link("查看全部", voicesUrl(lane.id, state.hours)));
  section.append(heading);
  const visible = items.slice(0, preview ? 2 : 10);
  if (!visible.length) {
    section.append(node("p", "这个时间范围内暂无可展示的主题。", "empty"));
  } else {
    section.append(...visible.map(item => card(item, state, preview ? "compact" : "row")));
  }
  if (!preview && items.length > visible.length) {
    const rest = items.slice(visible.length);
    const more = node("details", "", "voice-more");
    more.open = rest.some(item => item.id === state.topic || item.aliases.includes(state.topic));
    more.append(node("summary", `展开其余 ${rest.length} 篇`), ...rest.map(item => card(item, state)));
    section.append(more);
  }
  return section;
}

function featured(items, state) {
  const content = document.createDocumentFragment();
  const lead = items.find(item => item.photo && item.relatedNews.length) ||
    items.find(item => item.relatedNews.length) || items.find(lanes[0].matches) || items[0];
  if (!lead) return node("p", "这个时间范围内暂无主题文章。", "empty");

  const stage = node("section", "", "voice-featured");
  stage.append(node("h2", "本期关注", "voice-feature-label"));
  const stageGrid = node("div", "", "voice-feature-grid");
  stageGrid.append(card(lead, state, "lead"));
  const other = items.filter(item => item.id !== lead.id &&
    (item.relatedNews.length || item.signals > 1 || item.section === "voices")).slice(0, 2);
  if (other.length) {
    const rail = node("div", "", "voice-feature-rail");
    rail.append(...other.map(item => card(item, state, "side")));
    stageGrid.append(rail);
    stageGrid.classList.add("voice-feature-grid--with-rail");
  }
  stage.append(stageGrid);
  content.append(stage);

  const used = new Set([lead.id, ...other.map(item => item.id)]);
  const grid = node("div", "", "voice-lane-grid");
  for (const lane of lanes) {
    const matches = items.filter(item => lane.matches(item) && !used.has(item.id));
    const focused = matches.find(item => item.id === state.topic || item.aliases.includes(state.topic));
    if (focused && !matches.slice(0, 2).includes(focused)) {
      grid.append(laneSection(lane, [focused, ...matches.filter(item => item !== focused)], state, true));
      continue;
    }
    grid.append(laneSection(lane, matches, state, true));
  }
  content.append(grid);
  return content;
}

function controls(state) {
  const controls = node("div", "", "voice-controls");
  const tabs = node("nav", "", "voice-tabs");
  tabs.setAttribute("aria-label", "浏览主题");
  for (const mode of modes) {
    const anchor = link(mode.label, voicesUrl(mode.id, state.hours));
    if (mode === state.mode) anchor.setAttribute("aria-current", "page");
    tabs.append(anchor);
  }
  const times = node("nav", "", "voice-times range-links");
  times.setAttribute("aria-label", "时间范围");
  for (const hours of ["24", "48"]) {
    const anchor = link(`过去 ${hours} 小时`, voicesUrl(state.mode.id, hours));
    if (hours === state.hours) anchor.setAttribute("aria-current", "true");
    times.append(anchor);
  }
  controls.append(tabs, times);
  return controls;
}

export function renderVoices(app, query, data) {
  if (data.schema !== "GLOBAL_VOICE_ARTICLES_V1") throw new Error("Unexpected voices data");
  const state = {
    mode: modes.find(mode => mode.id === query.get("voiceView")) || modes[0],
    hours: query.get("hours") === "48" ? "48" : "24",
    topic: query.get("voiceTopic"),
  };
  const focused = state.topic && data.articles.find(item => item.id === state.topic || item.aliases.includes(state.topic));
  if (focused && state.mode.id !== "featured" && !state.mode.matches(focused)) {
    state.mode = lanes.find(lane => lane.matches(focused)) || modes[0];
  }
  const cutoff = Date.now() - Number(state.hours) * 3600_000;
  const items = data.articles.filter(item => item === focused || Date.parse(item.time) >= cutoff);
  const updated = [
    `最近核对 ${formatTime(data.checkedAt)}（北京时间）`,
    data.sources.some(row => row.status === "unavailable") ? "部分来源暂未更新" : "",
  ].filter(Boolean).join(" · ");
  const heading = node("header", "", "section-head voice-head");
  heading.append(node("h1", "全球声音"), node("p", updated, "range-caption"));

  const status = node("details", "", "voice-source-status");
  const list = node("ul");
  for (const source of data.sources) {
    const updatedAt = source.updatedAt ? formatTime(source.updatedAt) : "暂无成功记录";
    list.append(node("li", `${source.name} · ${updatedAt}${source.status === "unavailable" ? "（暂未更新）" : ""}`));
  }
  status.append(node("summary", "查看来源与更新时间"), list);
  const body = state.mode.id === "featured" ? featured(items, state) :
    laneSection(state.mode, items.filter(state.mode.matches), state);
  const view = node("div", "", "voices-view");
  view.append(heading, controls(state), body, status);
  app.replaceChildren(view);
}
