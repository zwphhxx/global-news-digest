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

function voicesUrl(view, hours, topic, page = 1) {
  const query = new URLSearchParams({view: "voices", voiceView: view, hours});
  if (topic) query.set("voiceTopic", topic);
  if (page > 1) query.set("voicePage", page);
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
  section.append(node("h3", name));
  const list = node("ul");
  for (const value of values) {
    const row = node("li");
    row.append(renderLink(value));
    list.append(row);
  }
  section.append(list);
  return section;
}

let briefRevision, briefRequest;

async function loadBrief(item, revision) {
  if (briefRevision !== revision) {
    briefRevision = revision;
    briefRequest = null;
  }
  briefRequest ||= fetch(`./voices-briefs.json?v=${encodeURIComponent(revision)}`, {cache: "no-cache"})
    .then(response => {
      if (!response.ok) throw new Error("Brief unavailable");
      return response.json();
    }).then(data => {
      if (data.schema !== "GLOBAL_VOICE_BRIEFS_V1" || data.revision !== revision) {
        throw new Error("Brief version differs from list");
      }
      return data.briefs;
    }).catch(error => {
      if (briefRevision === revision) briefRequest = null;
      throw error;
    });
  const brief = (await briefRequest)[item.id];
  if (!brief?.sections.length) throw new Error("Brief missing");
  return brief;
}

function relatedLink(value, state, item) {
  const query = new URLSearchParams(voicesUrl(state.mode.id, state.hours, item.id, state.page));
  query.set("issue", value.edition);
  query.set("story", value.story);
  const anchor = link(value.title, `?${query}`);
  anchor.dataset.openStory = "";
  return anchor;
}

function detail(item, state, brief) {
  const panel = node("div", "", "voice-detail");
  for (const section of brief.sections) {
    const block = node("section");
    block.append(node("h3", section.title), ...section.paragraphs.map(text => node("p", text)));
    if (section.sources.length) {
      const refs = node("p", "", "voice-section-sources");
      for (const value of section.sources) refs.append(sourceLink(value.label, value.url));
      block.append(refs);
    }
    panel.append(block);
  }
  if (item.relatedNews.length) panel.append(referenceList("全球新闻报道", item.relatedNews, value => relatedLink(value, state, item)));
  panel.append(referenceList("原文与来源", brief.sources, value => sourceLink(value.label, value.url)));
  return panel;
}

function openBrief(item, state) {
  const dialog = node("dialog", "", "voice-brief");
  dialog.setAttribute("aria-labelledby", "voice-brief-title");
  const top = node("header", "", "voice-brief-bar");
  const close = node("button", "关闭", "voice-action");
  close.type = "button";
  close.autofocus = true;
  close.addEventListener("click", () => dialog.close());
  top.append(node("span", "全球声音"), close);
  const article = node("article", "", "voice-brief-article");
  const title = node("h2", item.title);
  title.id = "voice-brief-title";
  article.append(dateMeta(item), title, node("p", item.summary, "voice-brief-intro"));
  const photo = item.photo;
  const image = picture(photo, "brief");
  if (image) {
    const credit = node("figcaption", "", "voice-credit");
    const description = photo.kind === "editorial-illustration" ? "AI 主题插画" :
      photo.kind === "event-photo" ? "现场照片" : "资料照";
    credit.append(document.createTextNode(`${description} · ${photo.label || photo.alt} · `),
      sourceLink(photo.credit, photo.creditUrl), document.createTextNode(" · "), sourceLink(photo.license, photo.licenseUrl));
    image.append(credit);
    article.append(image);
  }
  const content = node("div");
  article.append(content);
  dialog.append(top, article);
  dialog.addEventListener("close", () => {
    dialog.remove();
    if (!state.view.isConnected || !state.topic) return;
    const query = new URLSearchParams(location.search);
    if (query.get("voiceTopic") === state.topic) {
      query.delete("voiceTopic");
      history.replaceState(history.state, "", `?${query}`);
    }
  }, {once: true});
  state.view.append(dialog);
  dialog.showModal();
  async function read() {
    const status = node("p", "正在读取深读…", "empty");
    status.setAttribute("role", "status");
    content.replaceChildren(status);
    try {
      const brief = await loadBrief(item, state.briefRevision);
      if (dialog.open) content.replaceChildren(detail(item, state, brief));
    } catch {
      if (!dialog.open) return;
      const error = node("p", "深读暂时无法读取。", "empty");
      error.setAttribute("role", "alert");
      const retry = node("button", "重试", "voice-action");
      retry.type = "button";
      retry.addEventListener("click", read, {once: true});
      content.replaceChildren(error, retry);
    }
  }
  read();
}

function card(item, state, variant = "row") {
  const article = node("article", "", `voice-card voice-card--${variant}`);
  const image = picture(item.photo, variant);
  if (image) {
    article.classList.add("voice-card--pictured");
    article.append(image);
  }
  const copy = node("div", "", "voice-card-copy");
  if (state.topic === item.id || item.aliases.includes(state.topic)) article.dataset.voiceFocused = "";
  copy.append(dateMeta(item), node("h3", item.title, "voice-headline"));
  if (item.summary && item.summary !== item.title) copy.append(node("p", item.summary, "voice-teaser"));
  if (item.sourceNote && item.sourceNote !== item.summary && !item.hasBrief) {
    copy.append(node("p", item.sourceNote, "voice-teaser"));
  }
  const actions = node("div", "", "voice-card-actions");
  if (item.hasBrief) {
    const read = node("button", "阅读全文", "voice-action");
    read.type = "button";
    read.setAttribute("aria-haspopup", "dialog");
    read.setAttribute("aria-label", `阅读全文：${item.title}`);
    read.addEventListener("click", () => openBrief(item, state));
    actions.append(read);
  } else {
    const source = item.primarySource || item.sources?.[0];
    if (source) actions.append(sourceLink(source.label, source.url));
    if (item.relatedNews.length) {
      const related = relatedLink(item.relatedNews[0], state, item);
      related.textContent = "全球新闻报道";
      actions.append(related);
    }
  }
  copy.append(actions);
  article.append(copy);
  return article;
}

function laneSection(lane, items, state, preview = false) {
  const section = node("section", "", preview ? "voice-lane" : "voice-lane voice-lane--full");
  const heading = node("header", "", "voice-lane-head");
  heading.append(node("h2", lane.label));
  if (preview) heading.append(link("查看全部", voicesUrl(lane.id, state.hours)));
  section.append(heading);
  const perPage = 12;
  const pages = Math.max(1, Math.ceil(items.length / perPage));
  const focused = items.findIndex(item => item.id === state.topic || item.aliases.includes(state.topic));
  const page = focused >= 0 ? Math.floor(focused / perPage) + 1 : Math.min(state.page, pages);
  if (!preview) state.page = page;
  const visible = preview ? items.slice(0, 2) : items.slice((page - 1) * perPage, page * perPage);
  if (!visible.length) {
    section.append(node("p", "这个时间范围内暂无可展示的主题。", "empty"));
  } else {
    section.append(...visible.map(item => card(item, state, preview ? "compact" : "row")));
  }
  if (!preview && pages > 1) {
    const pagination = node("nav", "", "voice-pagination");
    pagination.setAttribute("aria-label", "主题分页");
    if (page > 1) pagination.append(link("上一页", voicesUrl(lane.id, state.hours, null, page - 1)));
    pagination.append(node("span", `第 ${page} / ${pages} 页`));
    if (page < pages) pagination.append(link("下一页", voicesUrl(lane.id, state.hours, null, page + 1)));
    section.append(pagination);
  }
  return section;
}

function featured(items, state) {
  const content = document.createDocumentFragment();
  const lead = items.find(item => item.photo && item.hasBrief) ||
    items.find(item => item.hasBrief) || items.find(lanes[0].matches) || items[0];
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
    page: Math.max(1, parseInt(query.get("voicePage"), 10) || 1),
    briefRevision: data.briefRevision,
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

  const body = state.mode.id === "featured" ? featured(items, state) :
    laneSection(state.mode, items.filter(state.mode.matches), state);
  state.view = node("div", "", "voices-view");
  state.view.append(heading, controls(state), body);
  app.replaceChildren(state.view);
  if (focused?.hasBrief) openBrief(focused, state);
}
