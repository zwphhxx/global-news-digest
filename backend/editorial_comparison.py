"""Replay fixed public material through both providers and the editorial filters."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
import os
from urllib.parse import parse_qs, urlsplit

from cloud_publish import request_openai
import company_reports as companies
from desk_model import kimi_response
from edition_validation import ROOT, timestamp
from voices_research import enrich_trends


def load(column, name):
    return json.loads((ROOT / "content" / column / f"{name}.json").read_bytes())


def compare(provider, voice_base, documents, history, end):
    os.environ["GND_DESK_PROVIDER"] = provider
    secret = os.environ["GND_OPENAI_API_KEY"]
    voice = deepcopy(voice_base)
    results = {}

    def research(endpoint, payload, key, timeout):
        column = "voices" if "topics" in json.loads(payload["input"]) else "companies"
        if column == "companies":
            scope = json.loads(payload["input"])
            scope["referenceDocuments"] = documents
            payload = {**payload, "input": json.dumps(scope, ensure_ascii=False),
                       "instructions": payload["instructions"] + "本次回放仅考虑 referenceDocuments 内的公告，必须核对原文及日期。"}
        payload["instructions"] += (
            "\n必须先调用网页搜索核对原文，再输出一个可用 json.loads 直接解析的 JSON 对象。"
            "禁止在 JSON 外加 Markdown、引文标记或说明。"
            + (' 顶层为 {"topics":[],"reading":[]}。'
               "每个 topics 元素含 index、title、text、association、urls，urls 写实际检索的完整原文链接。"
               if column == "voices" else ' 顶层为 {"events":[]}。用公告名称和发行人检索。')
        )
        model = "k3.1-pro" if provider == "kimi" else payload["model"]
        digest = sha256(payload["input"].encode()).hexdigest()
        result = (kimi_response(payload, column, timeout) if provider == "kimi"
                  else request_openai(endpoint, payload, key, timeout))
        sources = {source["url"] for row in result.get("output", [])
                   if row.get("type") == "web_search_call" and row.get("status") in (None, "completed")
                   for source in (row.get("action", {}).get("sources") or []) if source.get("url")}
        sources.update(a["url"] for row in result.get("output", []) for part in row.get("content", [])
                       for a in (part.get("annotations") or []) if a.get("type") == "url_citation" and a.get("url"))
        usage = {k: (result.get("usage") or {}).get(k) for k in ("input_tokens", "output_tokens", "total_tokens")}
        results[column] = {"provider": provider, "model": model, "input_sha256": digest,
                           "reported_sources": len(sources), "usage": usage,
                           "search_calls": sum(r.get("type") == "web_search_call" for r in result.get("output", []))}
        if column == "companies":
            allowed = {companies.safe_document(doc["url"]) for doc in documents}
            copied = deepcopy(result)
            for row in copied.get("output", []):
                for part in row.get("content", []):
                    if part.get("type") != "output_text":
                        continue
                    raw = part["text"].strip()
                    if raw.startswith("```"):
                        raw = raw.partition("\n")[2].rpartition("```")[0]
                    data = json.loads(raw)
                    events = data.get("events")
                    if not isinstance(events, list):
                        raise ValueError("Malformed company events list")
                    results[column]["submitted"] = len(events)
                    data["events"] = [event for event in events if isinstance(event, dict)
                                      and companies.safe_document(event.get("publicationTimeSource")) in allowed]
                    part["text"] = json.dumps(data, ensure_ascii=False)
            return copied
        return result

    try:
        enrich_trends(voice, research, secret, "gpt-5.4-mini")
        results.setdefault("voices", {})["accepted"] = [
            {"title": s["title"], "body": context["text"], "sources": context["sources"]}
            for s in voice["sections"]
            if (context := (s.get("trendContext") or s.get("readingContext")))]
    except (OSError, ValueError, KeyError, RuntimeError, TypeError) as exc:
        results.setdefault("voices", {})["error"] = type(exc).__name__

    # Run the actual company eligibility and deduplication logic using one fixed discovery batch.
    try:
        _, sections = companies.search_window(
            history, end.replace(hour=0), end, secret, research=research,
            queries=[("已固定的一手公告", [doc["url"] for doc in documents])])
        results.setdefault("companies", {})["accepted"] = [
            {k: s[k] for k in ("title", "paragraphs", "sources")} for s in sections]
    except (OSError, ValueError, KeyError, RuntimeError, TypeError) as exc:
        results.setdefault("companies", {})["error"] = type(exc).__name__
    for column, result in results.items():
        result["accepted_count"] = len(result.get("accepted", []))
        print("COMPARISON " + json.dumps({"column": column, "provider": provider, **result}, ensure_ascii=False), flush=True)


def main():
    voice = load("voices", "voices-20261213t17z")
    selected = []
    for section in voice["sections"][:5]:
        section = deepcopy(section)
        section.pop("trendContext", None)
        section.pop("readingContext", None)
        queries = [s for s in section["sources"] if "trends.google.com/" in s["url"] or "www.baidu.com/s?" in s["url"]]
        if not queries:
            continue
        section["sources"] = queries
        parameters = parse_qs(urlsplit(queries[0]["url"]).query)
        section["title"] = "热搜 " + (parameters.get("q") or parameters.get("wd") or [""])[0]
        section["paragraphs"] = []
        selected.append(section)
    voice["sections"] = selected
    voice["headline"] = selected[0]["title"]
    voice["summary"] = ""
    samples = ("companies-20261212t14z", "companies-20261212t22z", "companies-20261212t23z")
    documents = [{"url": a["url"], "published": s["published"], "title": s["title"]}
                 for name in samples for s in load("companies", name)["sections"]
                 for a in s["sources"][:1] if a["role"] == "primary" and s["published"] >= "2026-12-11"]
    end = datetime.fromisoformat("2026-12-12T23:00:00+00:00")
    history = [r for r in companies.read_reports(ROOT / "content" / "companies")
               if timestamp(r["windowEnd"]) < timestamp("2026-12-12T07:00:00Z")]
    print("FIXTURES " + json.dumps({"voice_sections": len(selected), "company_documents": documents}, ensure_ascii=False))
    for provider in ("openai", "kimi"):
        compare(provider, voice, documents, history, end)


if __name__ == "__main__":
    main()
