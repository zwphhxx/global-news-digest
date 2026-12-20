import json
from base64 import b64encode
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import cloud_covers as covers
from continuity import compile_series, directory
from reading_visuals import ATLAS, add_locator
from photo_reuse import photo_priority


class Visuals(TestCase):
    def test_sheet_geometry(self):
        sheet = Image.new("RGB",(1536,1024))
        for count in range(1,5):
            crops = list(covers.panel_crops(sheet,count))
            self.assertEqual(len(crops), count)
            self.assertTrue(all(c.width>=720 and c.height>=480 for c in crops))
        for count in (0,5,9):
            with self.assertRaises(ValueError):
                list(covers.panel_crops(sheet,count))
        with self.assertRaises(ValueError):
            list(covers.panel_crops(Image.new("RGB",(1024,768)),4))

    def test_sheet_through_save(self):
        sheet = Image.new("RGB",(1536,1024))
        for n in range(4):
            x,y = n%2,n//2
            sheet.paste((20*n,90,60),(1536*x//2,1024*y//2,1536*(x+1)//2,1024*(y+1)//2))
        buf=BytesIO()
        sheet.save(buf,format="PNG")
        calls=[]
        def fake(path,payload,secret,timeout):
            if path=="images/generations":
                calls.append(payload["size"])
                self.assertIn("2x2",payload["prompt"])
                self.assertIn("晶圆沿传输轨道",payload["prompt"])
                return {"data":[{"b64_json":b64encode(buf.getvalue()).decode()}]}
            self.assertIn("panels", payload["text"]["format"]["schema"]["properties"])
            result = {"panels": [dict(position=j, style="explainer" if j % 2 else "object",
                                     objects=["晶圆", "机台"], scene="洁净室里晶圆沿传输轨道进入光刻机台", direction=f"冷色漫射光和金属肌理视角{j}") for j in range(4, 0, -1)]}
            return {"output": [{"content": [{"type": "output_text", "text": json.dumps(result)}]}]}

        def review(payload, task, timeout):
            self.assertEqual(task, "cover-review")
            self.assertNotIn("tools", payload)
            images = [part["image_url"] for part in payload["input"][0]["content"]
                      if part["type"] == "input_image"]
            self.assertEqual(len(images), 4)
            self.assertTrue(all(url.startswith("data:image/jpeg;base64,") for url in images))
            # Shuffle review order and reject the third cell.
            result = {"results": [dict(position=j, approved=j != 3, prohibited_detail=False,
                                       description="硅晶圆与芯片制造机台") for j in range(4, 0, -1)]}
            return {"output": [{"type": "message", "content": [
                {"type": "output_text", "text": json.dumps(result)}]}]}

        saved=[]
        jobs=[(0,"issue",dict(id=f"s{j}",title="晶圆制造")) for j in range(4)]
        with TemporaryDirectory() as root, patch.dict("os.environ", {"GND_KIMI_API_KEY": "test"}), patch.object(
            covers, "lookup_photo", return_value=None
        ), patch.object(covers, "kimi_response", side_effect=review) as vision:
            covers.render_covers(Path(root),jobs,"unused",fake,[],saved.append)
            vision.assert_called_once()
            self.assertEqual(calls, ["1536x1024"])
            self.assertEqual([r["storyId"] for r in saved], [f"s{n}" for n in range(4) if n!=2])
            for r in saved:
                self.assertEqual(photo_priority(r["photo"]),.5)
                with Image.open(Path(root) / r["photo"]["url"].lstrip("/")) as tile:
                    self.assertEqual(tile.format,"WEBP")
                    self.assertAlmostEqual(tile.getpixel((100,100))[0],20*int(r["storyId"][1]),delta=5)

    def test_map_rules(self):
        for key in ATLAS:
            p=Path("frontend/diagrams")/f"atlas-{key}.svg"
            root=ElementTree.parse(p).getroot()
            self.assertEqual(root.attrib["viewBox"],"0 0 620 370")
            self.assertFalse(any(i.tag.endswith("script") for i in root.iter()))
        for kind in ("voice","news","company"):
            r=dict(item={"kind":kind,"title":"巴拉圭风暴影响复电","sources":[dict(url="url")]},reading={})
            add_locator(r)
            self.assertEqual(r["reading"]["visual"]["diagram"],"atlas-paraguay")
            r["reading"]={}
            r["item"]["title"]="巴拉圭公布物价指数"
            add_locator(r)
            self.assertFalse(r["reading"])


class Series(TestCase):
    def test_precise_groups_and_bounds(self):
        def row(n,topic="series-market-202612"):
            return dict(item=dict(topicId=topic,topicLabel="交易",kind="news",contentId=f"n{n}",
                                  sources=[dict(url=str(n))],title=f"{n}期",summary=f"第{n}次",
                                  windowEnd=f"2026-12-{n:02d}T00:00:00Z"))
        records=[row(n) for n in range(1,21)]
        compile_series(records,{})
        for n,r in enumerate(records):
            self.assertEqual(len(r["series"]["steps"]),12)
            self.assertEqual(r["series"]["steps"][n-r["series"]["start"]]["contentId"],r["item"]["contentId"])
        self.assertEqual(directory(records[::-1])[0]["count"],20)
        broad=[row(1,"country"),row(2,"country")]
        compile_series(broad,{})
        self.assertFalse(any("series" in r for r in broad))

    def test_duplicate_source_not_an_update(self):
        rows=[dict(item=dict(kind="news",contentId=str(n),sources=[dict(url="same")],title=str(n),
                             summary=str(n),topicId="series-foo-2026",topicLabel="单一事件",
                             windowEnd=f"2026-12-0{n}T00:00:00Z")) for n in (1,2)]
        compile_series(rows,{})
        self.assertFalse(directory(rows))
