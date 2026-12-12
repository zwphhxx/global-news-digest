"""Build Chinese reading copy with local, open-source translation models."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse
import re
import shutil
import unicodedata
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

MODELS = {
    ("en", "zh"): "translate-en_zh-1_9",
    ("ja", "en"): "translate-ja_en-1_1",
    ("pt", "en"): "translate-pt_en-1_9",
    ("bn", "en"): "translate-bn_en-1_9",
}
HAN = re.compile(r"[\u3400-\u9fff]")
JAPANESE = re.compile(r"[\u3040-\u30ff]")
BENGALI = re.compile(r"[\u0980-\u09ff]")
LATIN = re.compile(r"[A-Za-zÀ-ÿ]")
NAMES = {"Andy Bruce": "安迪·布鲁斯", "Mike Stone": "迈克·斯通", "Paul Krugman": "保罗·克鲁格曼"}
MODEL_MIRRORS = ("https://data.argosopentech.com/argospm/v1", "https://argos-net.com/v1")


# Exact technical titles have meanings that generic machine translation often misses.
REVIEWED_TITLES = {
    "aircraft translations": "飞机的平移运动",
    "fuselage": "飞机机身",
    "winglets": "翼尖小翼",
    "free fall without air resistance": "忽略空气阻力时的自由落体",
    "historical wind tunnel gallery": "历史风洞照片集",
    "forces on a rocket": "航天科普中的受力分析",
    "dead rising": "丧尸围城",
    "lady gaga witcher 4": "Lady Gaga 与《巫师4》",
}


def prepare_models(directory):
    directory.mkdir(parents=True, exist_ok=True)

    def prepare(item):
        (source, target), package = item
        folder = directory / f"{source}_{target}"
        if (folder / ".ready").is_file():
            return
        archive_path = directory / f"{package}.zip"
        try:
            for mirror in MODEL_MIRRORS:
                request = Request(f"{mirror}/{package}.argosmodel", headers={"User-Agent": "GlobalNewsDigest/1.0"})
                try:
                    with urlopen(request, timeout=40) as response, archive_path.open("wb") as output:
                        shutil.copyfileobj(response, output)
                    break
                except OSError as error:
                    print(f"{package}: {mirror}: {error}", flush=True)
            else:
                raise OSError(f"Could not download {package}")
            with ZipFile(archive_path) as archive:
                for member in archive.namelist():
                    parts = Path(member).parts
                    if len(parts) < 2 or ".." in parts or Path(member).is_absolute() or member.endswith("/"):
                        continue
                    relative = Path(*parts[1:])
                    if relative.parts[0] != "model" and relative != Path("sentencepiece.model"):
                        continue
                    destination = folder / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as contents, destination.open("wb") as output:
                        shutil.copyfileobj(contents, output)
            if not (folder / "model/model.bin").is_file() or not (folder / "sentencepiece.model").is_file():
                raise ValueError(f"Incomplete language package: {package}")
            (folder / ".ready").touch()
        except (OSError, BadZipFile, ValueError) as error:
            if source == "en":
                raise
            print(f"Optional language package unavailable: {source} ({error})", flush=True)
        finally:
            archive_path.unlink(missing_ok=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(prepare, MODELS.items()))


def detect(text, region):
    if JAPANESE.search(text):
        return "ja"
    if BENGALI.search(text):
        return "bn"
    if len(HAN.findall(text)) >= max(2, len(LATIN.findall(text)) // 3):
        return "zh"
    if region == "巴西":
        return "pt"
    return "en"


def complete_excerpt(text):
    if not text.endswith("…"):
        return text
    stop = list(re.finditer(r"[。！？]|[.!?](?=\s)", text))
    return text[:stop[-1].end()] if stop else ""


def usable_chinese(text):
    return bool(len(HAN.findall(text)) >= 2 and not re.search(r"[⁇�♪]|\{\s*\\", text)
                and not JAPANESE.search(text) and not BENGALI.search(text))


def chinese_translator(directory):
    import ctranslate2
    import sentencepiece

    @lru_cache(maxsize=4)
    def engine(source, target):
        package = directory / f"{source}_{target}"
        translator = ctranslate2.Translator(str(package / "model"), device="cpu", intra_threads=2)
        processor = sentencepiece.SentencePieceProcessor(model_file=str(package / "sentencepiece.model"))
        return translator, processor

    def step(text, source, target):
        translator, processor = engine(source, target)
        pieces = processor.encode(text, out_type=str)
        result = translator.translate_batch([pieces], beam_size=4, max_decoding_length=160)
        return processor.decode(result[0].hypotheses[0]).replace("▁", " ").strip()

    @lru_cache(maxsize=1000)
    def translate(text, region=""):
        if not text:
            return ""
        if reviewed := REVIEWED_TITLES.get(text.strip().casefold()):
            return reviewed
        if text in NAMES:
            return NAMES[text]
        source = detect(text, region)
        if source != "zh":
            if (source, "en") in MODELS:
                if not (directory / f"{source}_en/.ready").is_file():
                    return ""
                text = step(text, source, "en")
            text = step(text, "en", "zh")
        text = re.sub(r"(https?://|www\.)\S+", "", text).strip()
        text = text.replace("Frank Elderson", "弗兰克·埃尔德森").replace("Milano Finanza", "《米兰金融报》")
        text = re.sub(r"\bcpi\b", "CPI", text, flags=re.I)
        text = text.replace("资本化程度高", "资本充足")
        text = text.replace("南部非洲国家板球队", "南非国家板球队")
        if len(LATIN.findall(text)) < len(HAN.findall(text)) * 3:
            text = text.translate(str.maketrans({":": "：", ",": "，"}))
            text = re.sub(r"(?:\s*\.)+$", "。", text)
        return text if usable_chinese(text) else ""

    return translate


def localize(data, previous, translate):
    cache = {item.get("translationKey"): item for source in previous.get("sources", {}).values() for item in source.get("items", [])}
    for source in data["sources"].values():
        for item in source["items"]:
            if "title" not in item:
                continue
            title = item.pop("title")
            excerpt = item.pop("excerpt", "")
            references = item.get("related", [])
            is_trend = item["kind"] == "地区搜索趋势"
            if is_trend:
                item["trendQuery"] = title
                normalized = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", title).casefold()).strip()
                item["topicKey"] = sha256(normalized.encode()).hexdigest()
            reference_title = references[0]["title"] if references else ""
            key = sha256("\n".join(("zh-v4", title, excerpt, reference_title, item.get("region", ""))).encode()).hexdigest()
            cached = cache.get(key, {})
            if usable_chinese(cached.get("titleZh", "")):
                translated, summary = cached["titleZh"], cached.get("summaryZh", "")
            else:
                if is_trend and re.fullmatch(r"\d{3,}[A-Za-z]{0,2}", title):
                    translated = f"代码 {title.upper()} 相关搜索"
                else:
                    translated = translate(title, item.get("region", ""))
                summary = translate(complete_excerpt(excerpt))
                if reference_title:
                    supporting = translate(reference_title, item.get("region", ""))
                    if not translated:
                        translated = supporting
                    elif supporting and supporting != translated:
                        summary = "延伸报道：" + supporting
            if references:
                item["related"] = [{"url": reference["url"]} for reference in references]
                if is_trend:
                    for localized, reference in zip(item["related"], references):
                        headline = reference.get("title", "")
                        if headline:
                            copy = translate(headline, item.get("region", ""))
                            if copy:
                                localized["titleZh"] = copy
            item.update(translationKey=key, titleZh=translated, summaryZh=summary if summary != translated else "")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    prepare_models(parser.parse_args().model_dir)
