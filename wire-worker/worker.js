import { DurableObject } from "cloudflare:workers";
import { feeds, readFeed } from "./feeds.js";

export class WireStore extends DurableObject {
  async collect(time) {
    const current = await this.ctx.storage.get("state") || {validators: {}, items: []};
    const results = await Promise.allSettled(feeds.map(feed => readFeed(feed, current.validators[feed[0]] || {})));
    const successful = results.filter(result => result.status === "fulfilled").map(result => result.value);
    if (!successful.length) throw new Error("All publisher feeds failed");
    const items = new Map(current.items.map(item => [item.url, item]));
    for (const feed of successful) {
      current.validators[feed.source] = feed.validators;
      for (const item of feed.items) items.set(item.url, item);
    }
    current.items = [...items.values()].sort((a,b) => b.publishedAt.localeCompare(a.publishedAt)).slice(0,90);
    current.sources = successful.map(feed => feed.source);
    current.checkedAt = new Date(time).toISOString();
    const previous = await this.ctx.storage.get("state");
    if (!previous || previous.checkedAt < current.checkedAt) await this.ctx.storage.put("state", current);
  }

  async latest() {
    const state = await this.ctx.storage.get("state");
    return state && {checkedAt:state.checkedAt, sources:state.sources, items:state.items};
  }
}

const store = env => env.STORE.get(env.STORE.idFromName("publisher-headlines"));
export default {
  async scheduled(controller, env) {
    await store(env).collect(controller.scheduledTime);
  },
  async fetch(request, env) {
    if (new URL(request.url).pathname !== "/headlines.json" || request.method !== "GET") return new Response(null, {status:404});
    const latest = await store(env).latest();
    return Response.json(latest || {}, {status:latest ? 200 : 503, headers:{"Access-Control-Allow-Origin":"*", "Cache-Control":"no-store"}});
  }
};
