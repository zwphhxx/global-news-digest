"""Exercise the built Pages files. Only serve the output directory on loopback."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import shutil
import sys
from threading import Thread

from playwright.sync_api import sync_playwright


class Silent(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


root = Path(sys.argv[1]).resolve()
edits = json.loads(Path("content/identity/reading-edits.json").read_text())
for file in (root / "articles").glob("*/index.html"):
    html = file.read_text()
    for marker in ("跨窗口补报", "跨窗口重要补报", "本窗口新增", "本条属前窗口补报"):
        assert marker not in html, (file, marker)
for slug in edits:
    article = root / "articles" / slug
    record = json.loads((article / "item.json").read_text())
    assert record["item"]["displayTitle"] == edits[slug]["headline"], slug
    assert "跨窗口补报" not in (article / "index.html").read_text(), slug
    if "timeline" in edits[slug] or "visual" in edits[slug]:
        assert '<figure class="cover"' not in (article / "index.html").read_text(), slug

aliases = json.loads(Path("content/identity/reading-aliases.json").read_text())
for old, target in aliases.items():
    old_json = json.loads((root / "articles" / old / "item.json").read_text())
    canonical = json.loads((root / "articles" / target / "item.json").read_text())
    assert old_json["item"]["canonicalId"] == target
    assert old_json["item"]["sources"] == canonical["item"]["sources"]
    assert old_json["reading"] == canonical["reading"]

pages = ["", "?view=all&r=24h", "?view=voices", "?view=companies",
         "articles/news--china-winter-storm-interagency-preparations-20261211/",
         "articles/news--us-medicaid-26-states-work-requirement-grace-period-20261211/",
         "articles/voice--voices-20261212t10z-1/", "articles/company--company-event-2026-12-12-cnecc-002/"]
pages += [f"articles/{k}/" for k,v in edits.items() if ("visual" in v or "timeline" in v) and f"articles/{k}/" not in pages]
pages += ["?view=events&tab=series","articles/news--gambia-election-national-result-20261206/",
          "articles/news--sri-lanka-severe-weather-88138-affected-20261212/"]
pages += ["articles/news--india-bangladesh-ganges-water-treaty-lapse-20261212/",
          "articles/news--tokyo-uhc-forum-ten-health-compacts-20261212/",
          "articles/company--infineon-cumi-india-sic-wafer-partnership-2026-12-10/",
          "articles/voice--voices-20261212t12z-1/"]
widths = [320, 375, 390, 430, 740, 768, 1024, 1440]
with ThreadingHTTPServer(("127.0.0.1", 0), partial(Silent, directory=str(root))) as server, sync_playwright() as pw:
    Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/"
    browser = pw.chromium.launch(executable_path=shutil.which("google-chrome"))
    page = browser.new_page()
    page.set_default_timeout(6500)
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # Exercise the actual masthead cascade, including hover, keyboard and dark mode.
    page.goto(base)
    brand = page.locator(".brand")
    tails = brand.locator(".brand-tail")
    def wait_wordmark(opened):
        page.wait_for_function("""open => [...document.querySelectorAll('.brand-tail')].every(el =>
            Number(getComputedStyle(el).opacity) === Number(open) &&
            (open ? el.clientWidth > 0 && el.firstElementChild.scrollWidth <= el.clientWidth+1
                  : el.clientWidth === 0))""", arg=opened)

    for width in (320, 390, 560, 768, 1001, 1100, 1200, 1440):
        page.set_viewport_size({"width":width, "height":820})
        page.mouse.move(1, 200)
        wait_wordmark(False)
        nav = page.locator(".masthead-nav").bounding_box()
        tools = page.locator(".masthead-tools").bounding_box()
        brand.hover()
        wait_wordmark(width >= 560)
        box = brand.bounding_box()
        assert box["x"] + box["width"] <= (nav if width > 1000 else tools)["x"], (width, box, nav, tools)
        assert nav == page.locator(".masthead-nav").bounding_box(), width
        assert tools == page.locator(".masthead-tools").bounding_box(), width
        assert tails.count() == 3
    assert tails.first.evaluate("el => getComputedStyle(el).transitionDuration") != "0s"
    page.mouse.move(1, 200)
    wait_wordmark(False)
    page.emulate_media(reduced_motion="reduce")
    page.evaluate("document.documentElement.classList.add('dark')")
    page.locator(".skip-link").focus()
    page.keyboard.press("Tab")
    wait_wordmark(True)
    assert tails.first.evaluate("el => getComputedStyle(el).transitionDuration") == "0s"
    assert brand.locator(".brand-mark").evaluate("el => getComputedStyle(el).color === getComputedStyle(el.closest('.brand')).color")
    page.keyboard.press("Tab")
    wait_wordmark(False)
    page.emulate_media(reduced_motion="no-preference")
    for path in pages:
        print("Testing", path or "home", flush=True)
        page.goto(base + path)
        article = path.startswith("articles/")
        page.wait_for_selector(".article-bar" if article else "#app h1")
        for width in widths:
            page.set_viewport_size({"width":width,"height":820})
            overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            if overflow > 1:
                elements = page.evaluate("""Array.from(document.querySelectorAll('#app *'))
                    .filter(n => n.getBoundingClientRect().right > innerWidth+1).slice(0,6)
                    .map(n => [n.tagName,n.className, n.textContent.slice(0,30)])""")
                raise AssertionError((path, width, overflow, elements))
            if article:
                assert page.locator(".article .body").first.bounding_box()["width"] <= min(width, 701)
                assert page.locator(".article-citations a").count(), path
                assert not page.locator(".body > .article-citations").count(), path
                slug = path.split("/")[1]
                if path in pages[-4:-1]:
                    assert page.locator(".primer").is_visible()
                    assert page.locator(".explanation").is_visible()
                    assert page.locator(".mechanism li").count() >= 2
                if "timeline" in edits.get(slug, {}):
                    assert page.locator(".reading-dates dt").count() == 3
                if "visual" in edits.get(slug, {}):
                    spec = edits[slug]["visual"]
                    assert not page.locator(".reading-page .cover").count()
                    if "diagram" in spec:
                        page.wait_for_function("document.querySelector('.desk-figure img')?.naturalWidth > 0")
                    elif len(spec["series"]) > 1:
                        tabs = page.locator(".compare-tabs button")
                        tabs.last.click()
                        assert tabs.last.get_attribute("aria-pressed") == "true"
                        assert page.locator("[data-series]:visible").count() == 1
                        assert page.locator("[data-series]:visible").get_attribute("data-series") == str(len(spec["series"])-1)
                        tabs.first.click()
                if width in (390, 1440) and (path in pages[:8] or page.locator(".article-term").count()):
                    term = page.locator(".article-term").first
                    term.click()
                    bubble = page.locator(".term-bubble:visible")
                    bounds = bubble.bounding_box()
                    assert bounds["x"] >= -1 and bounds["x"] + bounds["width"] <= width+1, bounds
                    if width == 390:
                        assert abs(bounds["y"]+bounds["height"]-820) < 2, bounds
                    assert bubble.locator("a").first.get_attribute("href").startswith("https://")
                    before = page.evaluate("scrollY")
                    bubble.locator(".term-close").click()
                    assert term.get_attribute("aria-expanded") == "false"
                    assert abs(page.evaluate("scrollY") - before) <= 1
            else:
                assert not page.locator(".headline-unit").evaluate_all(
                    "nodes=>nodes.some(n=>n.clientWidth && n.scrollWidth>n.clientWidth+1)")
        if article:
            link = page.locator(".article-citations a").first
            fragment = link.get_attribute("href")
            link.click()
            assert page.locator(fragment).is_visible()
            assert page.url.endswith(fragment) and page.locator(fragment).count() == 1, page.url
    # Visit a source first. A stale citation hash must not displace a saved reading position.
    page.set_viewport_size({"width":390,"height":720})
    original = "articles/company--tsmc-november-revenue-2026-12-10/"
    page.goto(base + original)
    page.locator(".reading-page .article-citations a").first.click()
    link = page.locator(".reading-next a[data-content-id]").first
    link.evaluate("a => a.scrollIntoView({block:'center'})")
    before = page.evaluate("scrollY")
    assert before > 0
    link.click()
    page.locator("a[aria-label='返回上一篇']").click()
    page.wait_for_function("(y) => location.pathname.endsWith('/company--tsmc-november-revenue-2026-12-10/') && document.querySelector('details[data-entry=sources][open]') && Math.abs(scrollY-y) <= 2", arg=before)
    assert page.locator(".reading-next").first.is_visible()
    listing = json.loads((root/"tracking.json").read_text())["series"]
    for row in listing:
        assert len(set(i["contentId"] for i in row["steps"])) == len(row["steps"])
        for entry in row["steps"]:
            data = json.loads((root/"articles"/entry["contentId"]/"item.json").read_text())
            assert data["series"]["id"] == row["id"]
    sample = next(s for s in listing if s["id"] == "gambia-election-2026")
    first,second = sample["steps"][:2]
    page.evaluate("localStorage.removeItem('gnd.read.v1');localStorage.removeItem('gnd.series.v1')")
    page.goto(base+"articles/"+first["contentId"]+"/")
    page.wait_for_function("document.querySelector('.desk-figure img')?.naturalWidth > 0")
    assert page.locator(".series-strip summary b").inner_text() == f"1 / {sample['count']}"
    page.locator(".follow-update summary").click()
    assert page.locator(".follow-update p").is_visible()
    assert page.locator(".follow-update a").get_attribute("data-content-id") == sample["steps"][-1]["contentId"]
    page.locator(".series-strip summary").click()
    assert page.locator(".series-strip li").count() == len(sample["steps"])
    page.locator(".series-end h3 a").click()
    page.wait_for_function("id => location.pathname.includes(id) && document.querySelector('.series-strip summary b')?.textContent.startsWith('2 /')",arg=second["contentId"])
    assert "上次读后新增" not in page.locator(".series-brief").inner_text()
    page.goto(base+"?view=events&tab=series")
    row=page.locator(".series-row").filter(has_text=sample["label"])
    assert row.locator(".series-action").get_attribute("data-content-id") == sample["steps"][2]["contentId"]
    page.evaluate("([key,ids]) => localStorage.setItem('gnd.series.v1',JSON.stringify([[key,ids]]))",
                  [sample["id"], [second["windowEnd"],first["contentId"],second["contentId"]]])
    page.reload()
    assert "上次读后新增" in row.locator(".tagline").inner_text()
    row.locator(".series-action").click()
    page.wait_for_function("id=>location.pathname.includes(id) && document.querySelector('.series-brief')?.textContent.includes('上次读后新增')",arg=sample["steps"][2]["contentId"])
    assert not errors, errors
    print(f"{len(pages)*len(widths)} responsive checks passed")
    # A full-width object-fit box can hide side gutters. Check the painted photo.
    photo_page = browser.new_page()
    photo_page.set_content('<!doctype html><main class="shell"><article class="article reading-page">'
                           '<figure class="cover"><a class="full-image"><img></a>'
                           '<figcaption></figcaption></figure></article></main>')
    photo_page.add_style_tag(path=str(root / "styles.css"))
    for w, h, caption_class in [(960, 1360, ""), (1920, 1080, "media-caption")]:
        photo_page.evaluate("""async ([w,h,cls]) => {
            const caption = document.querySelector('figcaption');
            caption.className = cls;
            caption.textContent = '资料图 · ' + 'LongPhotoCredit'.repeat(12);
            const img = document.querySelector('img');
            img.src = 'data:image/svg+xml,' + encodeURIComponent(
                `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"/>`);
            await img.decode();
        }""", [w, h, caption_class])
        for width in widths:
            photo_page.set_viewport_size({"width": width, "height": 820})
            image = photo_page.locator("img").bounding_box()
            caption = photo_page.locator("figcaption").bounding_box()
            painted = min(image["width"], image["height"] * w / h)
            left = image["x"] + (image["width"] - painted) / 2
            assert painted > 0 and abs(left - caption["x"]) <= 1, (width, image, caption)
            assert abs(painted - caption["width"]) <= 1, (width, image, caption)
            assert photo_page.locator("figcaption").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    photo_page.close()
    # Exercise the opt-in reading stream against the same release as the normal articles.
    stream = browser.new_page()
    stream.set_default_timeout(7000)
    stream.on("pageerror",lambda err: errors.append(str(err)))
    stream.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    stream.goto(base+"read.html")
    stream.locator("#next .next").wait_for()
    def check_responsive():
        for width, height in [(320,568),(375,667),(390,844),(430,932),(667,375),(700,880),
                              (701,880),(768,1024),(1024,768),(1440,900),(1920,1080)]:
            stream.set_viewport_size({"width":width,"height":height})
            assert stream.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), width
            assert stream.evaluate("""() => Array.from(document.querySelectorAll('nav button')).every(el => {
                const box=el.getBoundingClientRect();
                return box.width>=43.9 && box.height>=43.9 && box.right<=innerWidth &&
                    el.scrollWidth<=el.clientWidth+1;
            })"""), width
            stream.evaluate("new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(true))))")
            img = stream.locator(".cover img")
            if img.count():
                assert img.first.evaluate("""el => {
                    if(!el.naturalWidth) return true;
                    const b=el.getBoundingClientRect();
                    const c=el.closest("figure").querySelector("figcaption").getBoundingClientRect();
                    const painted=Math.min(b.width,b.height*el.naturalWidth/el.naturalHeight);
                    return Math.abs(c.width-painted)<2 && Math.abs(c.left-b.left-(b.width-painted)/2)<2;
                }"""), width
    stream.wait_for_function("Array.from(document.images).every(img=>img.complete)")
    check_responsive()
    # A scroll alone must not advance. Only a second vertical gesture at the end does.
    stream.set_viewport_size({"width":390,"height":750})
    start_url = stream.url
    stream.wait_for_function("Array.from(document.images).every(img=>img.complete)")
    stream.evaluate("scrollTo(0,document.documentElement.scrollHeight)")
    stream.wait_for_function("innerHeight+scrollY>=document.documentElement.scrollHeight-8")
    assert stream.url == start_url
    stream.evaluate("""() => {
      const fire = (kind, y) => {
        const el = document.getElementById("next");
        const touch = new Touch({identifier:1,target:el,clientX:128,clientY:y});
        el.dispatchEvent(new TouchEvent(kind,{bubbles:true,touches:kind==="touchstart"?[touch]:[],changedTouches:[touch]}));
      };
      fire('touchstart',490);
      fire('touchend',300);
    }""")
    stream.wait_for_function("url => location.href !== url", arg=start_url)
    stream.go_back()
    stream.locator("#body").wait_for()
    assert stream.url == start_url
    stream.wait_for_function("scrollY>0")
    seen = set()
    for _ in range(4):
        stream.locator("#next .next").wait_for()
        assert stream.url not in seen
        seen.add(stream.url)
        stream.locator("#next .next").click()
    stream.locator("#next .next").wait_for()
    stream.get_by_role("button",name="阅读偏好").click()
    stream.locator("#fields button").first.click()
    assert stream.locator("#personal").is_checked()
    stream.locator("dialog form button").click()
    stream.locator("nav [data-act=explore]").click()
    stream.locator(".story").first.click()
    stream.locator("#body").wait_for()
    stream.locator("nav [data-act=magazine]").click()
    stream.locator(".catalog .cover").wait_for()
    stream.wait_for_function("Array.from(document.images).every(img=>img.complete)")
    check_responsive()
    stream.emulate_media(color_scheme="dark")
    stream.locator("nav [data-act=explore]").click()
    stream.locator(".catalog details").first.locator("summary").click()
    check_responsive()
    for width, height in [(320,568), (667,375), (768,1024)]:
        stream.set_viewport_size({"width":width,"height":height})
        stream.get_by_role("button", name="阅读偏好").click()
        assert stream.locator("dialog").evaluate("""el=>el.scrollWidth<=el.clientWidth+1 &&
            el.getBoundingClientRect().bottom<=innerHeight+1""")
        stream.keyboard.press("Escape")
    # A synthetic translated source brief stays in this browser context only.
    brief_row = next(r for r in json.loads((root/"reading-supply.json").read_bytes())["items"] if r["kind"]=="voice")
    body_path = "articles/"+brief_row["id"]+"/item.json"
    fixture = json.loads((root/body_path).read_bytes())
    fixture["body"]["sourceBrief"] = {"translated":True, "title":"LongSourceHeadline"*9}
    fixture["item"]["sourcePublishedAt"] = brief_row["time"]
    stream.route(base+body_path, lambda route:route.fulfill(json=fixture))
    stream.goto(base+"read.html?start="+brief_row["id"])
    stream.locator(".origin a").wait_for()
    assert stream.locator(".origin a").get_attribute("href") == fixture["item"]["sources"][0]["url"]
    check_responsive()
    stream.close()
    assert not errors, errors
    browser.close()
    server.shutdown()
