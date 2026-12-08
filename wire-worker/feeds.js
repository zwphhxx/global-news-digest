import { XMLParser } from "fast-xml-parser";

export const feeds = [
  ["BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"],
  ["NASA", "https://www.nasa.gov/feed/"],
  ["Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"]
];
const parser = new XMLParser({ processEntities: true, parseTagValue: false });

export async function readFeed([source, url], saved) {
  const headers = new Headers();
  if (saved.etag) headers.set("If-None-Match", saved.etag);
  if (saved.lastModified) headers.set("If-Modified-Since", saved.lastModified);
  const res = await fetch(url, {headers, signal: AbortSignal.timeout(12000)});
  if (res.status === 304) return { source, items: [], validators: saved };
  if (!res.ok) throw new Error(source + " HTTP " + res.status);
  const raw = parser.parse(await res.text()).rss?.channel?.item;
  const items = (Array.isArray(raw) ? raw : [raw]).slice(0, 24)
    .filter(item => typeof item?.title === "string" && /^https:\/\//.test(item.link) && Number.isFinite(Date.parse(item.pubDate)))
    .map(item => ({source, title: item.title, url: item.link, publishedAt: new Date(item.pubDate).toISOString()}));
  if (!items.length) throw new Error(source + " returned no headlines");
  return {source, items, validators: {etag: res.headers.get("etag"), lastModified: res.headers.get("last-modified")}};
}

