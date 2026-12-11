"""Versioned editorial policy and mechanical checks, separate from fact verification."""
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit

RULES = json.loads(Path(__file__).with_name("editorial-rules.json").read_text(encoding="utf-8"))
VERSION = RULES["version"]

PLACEHOLDERS = re.compile(r"[�⁇]|cite|语Name\b|\[(?:TODO|TBD|NAME)\]|待补充占位|(?i:\bplaceholder\b)")
BAD_NAME = re.compile(r"风景名胜镇|\b(?:first|last) name\b", re.I)
SPREAD = re.compile(r"全球民意|全世界.{0,4}(?:同意|反对|关注)|网民一致", re.I)
UNCERTAIN = re.compile(r"可能|或与|无法确认|未能确认|尚不清楚|关注点或")
DATE_LITERAL = re.compile(r"(\d{4}-\d{2}-\d{2})(?!\d)")
TRANSACTION = {
    "proposed": re.compile(r"(?:已|于.{0,18})(?:完成收购|完成交割|正式交割)"),
    "signed": re.compile(r"(?:已|于.{0,18})(?:完成收购|完成交割|正式交割)"),
    "approved": re.compile(r"(?:已|于.{0,18})(?:完成收购|完成交割|正式交割)"),
    "closed": re.compile(r"(?:拟议中的|计划|拟于).{0,16}(?:完成交割|进行交割)"),
}


def comparable_text(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def valid_day(value):
    if not isinstance(value, str) or not DATE_LITERAL.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def text_issues(title, paragraphs):
    texts = [title, *paragraphs]
    problems = []
    if any(PLACEHOLDERS.search(text) or any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text)
           for text in texts):
        problems.append("abnormal-text")
    if any(BAD_NAME.search(text) for text in texts):
        problems.append("ambiguous-entity")
    if any(not valid_day(match) for text in texts for match in DATE_LITERAL.findall(text)):
        problems.append("invalid-date")
    keys = [comparable_text(text) for text in paragraphs if len(comparable_text(text)) >= 12]
    if len(set(keys)) < len(keys) or any(
        left.rstrip("了") == right.rstrip("了")
        for index, left in enumerate(keys) for right in keys[index + 1:]
    ):
        problems.append("repeated-copy")
    return problems


def publication_review(item, documents):
    problems = text_issues(item["title"], item["paragraphs"])
    stage = item.get("transactionStage")
    if stage and stage not in RULES["statistics"]["stages"]:
        problems.append("invalid-transaction-stage")
    elif stage in TRANSACTION and TRANSACTION[stage].search(" ".join([item["title"], *item["paragraphs"]])):
        problems.append("transaction-stage-mismatch")
    numbers = item.get("numbers")
    if numbers is not None and not isinstance(numbers, list):
        return [*problems, "invalid-numeric-evidence"]
    for row in numbers or []:
        if not isinstance(row, dict):
            problems.append("invalid-numeric-evidence")
            continue
        try:
            valid_value = Decimal(str(row.get("value"))).is_finite()
        except InvalidOperation:
            valid_value = False
        currency = row.get("currency")
        unit = row.get("unit")
        period = row.get("period")
        if not valid_value or unit not in RULES["statistics"]["units"]:
            problems.append("invalid-number-or-unit")
        if (unit in ("元", "千元", "万元", "百万元", "亿元") and not currency) or (
            currency is not None and currency not in RULES["statistics"]["currencies"]
        ):
            problems.append("invalid-currency")
        if not isinstance(period, str) or not period.strip():
            problems.append("missing-statistical-period")
        if row.get("sourceUrl") not in documents:
            problems.append("unsubstantiated-number")
    return list(dict.fromkeys(problems))


def evidence_key(value):
    return sha256("\n".join(str(part or "") for part in value).encode("utf-8")).hexdigest()[:20]


def background_link(url):
    value = urlsplit(url)
    return value.scheme == "https" and value.hostname and value.path.strip("/") and (
        value.hostname not in RULES["source"]["discoveryOnlyHosts"] and not (value.username or value.password)
    )


def editorial_importance(value):
    return value if isinstance(value, str) and value in RULES["importance"] else None


def trend_evidence(title, paragraph, association, references):
    if not references or association not in (None, "explicit", "possible") or SPREAD.search(paragraph):
        return False
    if association == "explicit" and len({urlsplit(row["url"]).hostname for row in references}) < 2:
        return False
    if association != "explicit" and not UNCERTAIN.search(paragraph):
        return False
    return not text_issues(title, [paragraph])
