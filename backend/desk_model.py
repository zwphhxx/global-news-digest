"""Provider routing for the Reading desk's schema-constrained text tasks."""
import json
import os
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from .model_usage import CallBudget, kimi_call_limit, record
    from .reading_brief import request_brief
else:
    from model_usage import CallBudget, kimi_call_limit, record
    from reading_brief import request_brief

KIMI_CALLS = CallBudget()


def kimi_budget_exhausted():
    return KIMI_CALLS.exhausted(kimi_call_limit())

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check_shape(value, schema):
    kind = schema["type"]
    expected = {"object": dict, "array": list, "integer": int, "string": str, "boolean": bool}
    if type(value) is not expected[kind]:
        raise ValueError("Unexpected JSON type")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("Invalid choice")
    if kind == "object":
        if set(value) != set(schema["properties"]):
            raise ValueError("Unexpected fields")
        for key, child in value.items():
            check_shape(child, schema["properties"][key])
    if kind == "array":
        for item in value:
            check_shape(item, schema["items"])


def rejection_category(error):
    # Never log upstream bodies, which can contain echoed credentials or input.
    body = error.read(8192).decode("utf-8", "replace").lower()
    for category, markers in (
        ("client_restricted", ("coding agent", "coding tool", "coding client", "only available for coding", "仅支持编程")),
        ("region", ("region", "country", "territory", "地区")),
        ("quota", ("quota", "balance", "rate limit", "usage limit", "额度")),
        ("membership", ("subscription", "membership", "upgrade", "plan tier", "会员")),
        ("model_access", ("model_not_found", "access to model", "model permission", "access this model")),
        ("credential", ("invalid api key", "authentication", "invalid_authentication")),
        ("network", ("cloudflare", "ip address", "<html")),
        ("permission", ("permission", "forbidden", "access denied")),
    ):
        if any(marker in body for marker in markers):
            return category
    return "unknown"


class DiscoveryError(ValueError):
    """Machine-readable major-search failure; emits no response body."""
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def completed_search_urls(result):
    urls = []
    for event in result.get("output") or []:
        if not isinstance(event, dict) or event.get("type") != "web_search_call" or event.get("status") != "completed":
            continue
        action = event.get("action")
        if not isinstance(action, dict):
            continue
        for source in action.get("sources") or []:
            if not isinstance(source, dict):
                continue
            url = source.get("url")
            if not isinstance(url, str) or len(url) > 2048:
                continue
            try:
                parts = urlsplit(url)
                if parts.scheme == "https" and parts.hostname and not parts.username and not parts.password:
                    urls.append(url)
            except ValueError:
                continue
    return list(dict.fromkeys(urls))


def kimi_response(payload, task, timeout=75, *, discovery_only=False):
    key = os.environ.get("GND_KIMI_API_KEY")
    if not key:
        raise ValueError("GND_KIMI_API_KEY missing")
    host = {"cn": "api.kimi.com", "global": "api.kimi.ai"}[os.getenv("GND_KIMI_REGION") or "global"]
    data = dict(payload, model="k3.1-pro", reasoning={"effort": "low"})
    if "tools" in data:
        data["tools"] = [{"type": "web_search"}]
        for field in ("tool_choice", "max_tool_calls"):
            data.pop(field, None)
    else:
        schema = data.pop("text")["format"]["schema"]
        data["instructions"] += "\nReturn JSON matching: " + json.dumps(schema)
        data["max_output_tokens"] = payload.get("max_output_tokens", 4096) if (task.startswith(("major-", "cover-")) or task == "daily-editorial-review") else 4096
    req = Request(f"https://{host}/coding/v1/responses", data=json.dumps(data).encode(),
                  headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    if not KIMI_CALLS.reserve(kimi_call_limit()):
        raise RuntimeError("Kimi call budget exhausted for this run")
    try:
        with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"Kimi HTTP {exc.code} ({rejection_category(exc)}), no automatic retry") from None
    except (URLError, TimeoutError):
        raise RuntimeError("Kimi unavailable, no automatic retry") from None

    record_usage(result, task, "kimi")
    if result.get("status") != "completed":
        if not discovery_only:
            raise ValueError("Incomplete Kimi response")
        detail = result.get("incomplete_details")
        capped = (result.get("status") == "incomplete" and isinstance(detail, dict)
                  and detail.get("reason") == "max_output_tokens")
        if capped and completed_search_urls(result):
            print("GND_KIMI_DISCOVERY truncated_final_text_completed_search_sources", flush=True)
        else:
            raise DiscoveryError("search_token_cap_no_sources" if capped else "search_provider_incomplete")
    return result


def request_research(endpoint, payload, secret, timeout):
    if endpoint != "responses" or not payload.get("tools"):
        raise ValueError("Expected a research request")
    result = kimi_response(payload, "research", timeout)
    if not any(item.get("type") == "web_search_call" and item.get("status") == "completed"
               and any(isinstance(source, dict) and isinstance(source.get("url"), str)
                       and source["url"].startswith("https://") and urlsplit(source["url"]).hostname
                       for source in item.get("action", {}).get("sources") or [])
               for item in result.get("output", [])):
        raise ValueError("Kimi response lacks completed search sources")
    return result


def request_text(payload, openai_key, task):
    provider = os.getenv("GND_DESK_PROVIDER") or "openai"
    if provider == "kimi":
        result = kimi_response(payload, task)
    elif provider == "openai":
        result = request_brief(json.dumps(payload, ensure_ascii=False).encode(), openai_key)
    else:
        raise ValueError("Unknown desk provider")
    if provider == "openai":
        record_usage(result, task, provider)
    if result.get("status") != "completed":
        raise ValueError("Incomplete response")
    raw = "".join(c["text"] for m in result["output"] for c in m.get("content", [])
                  if c.get("type") == "output_text")
    value = json.loads(raw)
    check_shape(value, payload["text"]["format"]["schema"])
    if task == "triage":
        indices = sorted(i for group in value.values() for i in group)
        if indices != list(range(len(json.loads(payload["input"])))):
            raise ValueError("Incomplete or duplicate grades")
    return value


def record_usage(result, task, provider):
    counters = record(provider, result.get("model"), result.get("usage"), task=task, endpoint="responses")
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            print(f"- {provider} / {task} · input {counters.get('input_tokens', 'unknown')} "
                  f"· output {counters.get('output_tokens', 'unknown')}", file=out)
