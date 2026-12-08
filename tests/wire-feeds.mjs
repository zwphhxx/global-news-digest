import assert from "node:assert/strict";
import {readFeed} from "../wire-worker/feeds.js";

const feed = ["Example", "https://example.org/feed"];
const original = globalThis.fetch;
try {
  const date = "Tue, 08 Dec 2026 12:00:00 GMT";
  globalThis.fetch = async () => new Response(`<rss><channel><item><title><![CDATA[Test & details]]></title><link>https://example.org/test</link><pubDate>${date}</pubDate></item></channel></rss>`, { headers:{etag:'"a"'} });
  const fresh = await readFeed(feed, {});
  assert.equal(fresh.items[0].title, "Test & details");
  assert.equal(fresh.items[0].publishedAt, "2026-12-08T12:00:00.000Z");
  globalThis.fetch = async (_, options) => {
    assert.equal(options.headers.get("If-None-Match"), '"a"');
    return new Response(null, {status:304});
  };
  const unchanged = await readFeed(feed, fresh.validators);
  assert.deepEqual(unchanged.items, []);
  assert.deepEqual(unchanged.validators, fresh.validators);
  globalThis.fetch = async () => new Response("<rss/>");
  await assert.rejects(readFeed(feed, {}), /no headlines/);
  console.log("RSS, conditional requests and empty-source handling passed");
} finally { globalThis.fetch = original; }
