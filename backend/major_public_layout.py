"""Narrow adapters for two verified public article layouts; no access bypass."""
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import re

VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
NOISE = frozenset("aside footer form nav script style noscript figure".split())
ABS_BODY = "field--name-field-abs-text-paragraph-content"
ABS_DATE = "field--name-field-abs-release-date"


class PublicArticle(HTMLParser):
    def __init__(self, site):
        super().__init__(convert_charrefs=True)
        self.site = site
        self.stack, self.paragraphs, self.release = [], [], []
        self.blocked = False
        self.body_roots = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        prev = self.stack[-1] if self.stack else ("",False,False,False,None)
        _, body, skip, stamp, _ = prev
        if self.site == "abs":
            if ABS_BODY in classes:
                body = True
                self.body_roots += 1
            stamp = stamp or ABS_DATE in classes
        elif tag == "article":
            if not attrs and not body:
                body = True
                self.body_roots += 1
            else:
                skip = True  # nested/related cards are not article paragraphs
        skip = skip or tag in NOISE
        if body and not skip and (
            tag == "table" or any(re.search(r"paywall|subscriber-only", k, re.I) for k in classes)
        ):
            self.blocked = True
        if tag not in VOID:
            self.stack.append((tag,body,skip,stamp,[] if body and not skip and tag=="p" else None))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0] == tag:
                for _,_,_,_,parts in reversed(self.stack[i:]):
                    if parts is not None:
                        text = re.sub(r"\s+"," ","".join(parts)).strip()
                        if text:
                            self.paragraphs.append(text)
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not self.stack or self.stack[-1][2]:
            return
        if self.stack[-1][3]:
            self.release.append(data)
        for frame in reversed(self.stack):
            if frame[4] is not None:
                frame[4].append(data)
                break

    def body(self):
        text = " ".join(self.paragraphs)
        if (not self.body_roots or (self.site == "abc" and self.body_roots != 1) or self.blocked
            or not 450 <= len(text) <= 12000
            or re.search(r"continue reading|subscribe to read|read the full|sign in to read",text,re.I)):
            return ""
        return text

    def abs_issued(self):
        stamps = set(re.findall(r"\b(\d{1,2}/\d{1,2}/\d{4})\s+(\d{1,2}:\d{2})(am|pm)\s+(AEDT|AEST)\b",
                                " ".join(self.release),re.I))
        if len(stamps) != 1:
            return None
        date, time, part, zone = next(iter(stamps))
        local = datetime.strptime(date+" "+time+part.upper(),"%d/%m/%Y %I:%M%p")
        return local.replace(tzinfo=timezone(timedelta(hours=11 if zone.upper()=="AEDT" else 10))).astimezone(timezone.utc).isoformat()


def read_public_layout(url, html, *, date_reader):
    if url.startswith("https://www.abs.gov.au/media-centre/media-releases/"):
        parsed = PublicArticle("abs")
        parsed.feed(html)
        parsed.close()
        body, date = parsed.body(), parsed.abs_issued()
    elif url.startswith("https://www.abc.net.au/news/"):
        parsed = PublicArticle("abc")
        parsed.feed(html)
        parsed.close()
        body = parsed.body()
        date = date_reader({"url":url}) if body else None
    else:
        return None
    return (body,date) if body and date else None
