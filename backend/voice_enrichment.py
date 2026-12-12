"""Store citation-backed reading additions without rewriting a frozen Voices report."""
from copy import deepcopy
import json
from urllib.parse import urlsplit

if __package__:
    from .content_items import voice_identity, write_json
    from .editorial_rules import RULES, background_link, trend_evidence
else:
    from content_items import voice_identity, write_json
    from editorial_rules import RULES, background_link, trend_evidence

SCHEMA = "VOICE_ENRICHMENT_V1"


def sections_by_id(report):
    return {
        voice_identity(report, section, position, {})[0]: section
        for position, section in enumerate(report["sections"], start=1)
    }


def allowed_terms(rows):
    result = {}
    for row in rows:
        url = urlsplit(row.get("url", ""))
        if (row.get("term") and row.get("definition") and url.scheme == "https"
            and url.hostname in RULES["terms"]["hosts"] and url.path.startswith("/wiki/")):
            result[row["term"]] = {key: row[key] for key in ("term", "definition", "aliases", "url") if key in row}
    return result


def valid_context(context):
    sources = context.get("sources", [])
    if not all(row.get("label") and background_link(row.get("url", "")) for row in sources):
        raise ValueError("Trend addition contains a missing or unsupported source")
    if not trend_evidence("", context.get("text", ""), context.get("association"), sources):
        raise ValueError("Trend addition lacks a qualified explanation and evidence")
    return {key: context[key] for key in ("text", "sources", "association") if key in context}


def apply_enrichment(report, directory):
    if directory is None:
        return
    path = directory / f'{report["id"]}.json'
    if not path.is_file():
        return
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    if sidecar["schema"] != SCHEMA or sidecar["reportId"] != report["id"]:
        raise ValueError(f"Invalid Voices enrichment: {path.name}")
    keys = sections_by_id(report)
    for key, context in sidecar["sections"].items():
        if key not in keys:
            raise ValueError(f"No stable Voice section for enrichment: {key}")
        keys[key].setdefault("trendContext", valid_context(context))
    for key, data in sidecar.get("reading", {}).items():
        if key not in keys:
            raise ValueError(f"No stable Voice section for reading context: {key}")
        for field in ("glossary", "companies", "eventIdentity", "topicId", "topicSourceUrl", "readingContext"):
            if field in data:
                keys[key][field] = data[field]
    terms = allowed_terms(sidecar.get("glossary", []))
    if terms:
        original = {row["term"]: row for row in report.get("glossary", [])}
        for term, entry in terms.items():
            if not (original.get(term) or {}).get("definition"):
                original[term] = entry
        report["glossary"] = list(original.values())


def enrich_frozen(frozen, directory, enrich):
    candidate = deepcopy(frozen)
    apply_enrichment(candidate, directory)
    count = enrich(candidate)
    source = sections_by_id(frozen)
    entries = {
        key: valid_context(section["trendContext"])
        for key, section in sections_by_id(candidate).items()
        if section.get("trendContext") and not source[key].get("trendContext")
    }
    reading = {}
    for key, section in sections_by_id(candidate).items():
        changes = {field: section[field] for field in ("glossary", "companies", "eventIdentity", "topicId", "topicSourceUrl", "readingContext")
                   if section.get(field) and section[field] != source[key].get(field)}
        if changes:
            reading[key] = changes
    if entries or reading:
        terms = allowed_terms(candidate.get("glossary", []))
        write_json(directory / f'{frozen["id"]}.json', {
            "schema": SCHEMA, "reportId": frozen["id"], "sections": entries, "reading": reading, "glossary": list(terms.values()),
        })
    return count or bool(reading) or any(section.get("trendContext") for section in candidate["sections"])
