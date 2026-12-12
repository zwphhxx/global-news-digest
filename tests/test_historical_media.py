import io
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from historical_media import materialize, inventory, unpack


class HistoricalMedia(unittest.TestCase):
    def test_scoped_restore_and_integrity(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, out, mirror = [root / item for item in ("content", "dist", "mirror")]
            src.mkdir()
            mirror.mkdir()
            name = sha256(b"image").hexdigest() + ".jpg"
            (src / "media-history.json").write_text(json.dumps({"revision":"a"*40,"images":[name]}))
            (mirror / name).write_bytes(b"image")
            with patch.dict("os.environ", GND_MEDIA_DIR=str(mirror)):
                materialize(src, out)
                self.assertEqual((out/name).read_bytes(), b"image")
                self.assertFalse((src/"media").exists())
                (out/name).write_bytes(b"broken")
                materialize(src,out)
                self.assertEqual((out/name).read_bytes(),b"image")
                (out/name).unlink()
                (mirror/name).write_bytes(b"wrong")
                with patch("historical_media.snapshot") as backup, patch("historical_media.read_copy",return_value=b"wrong"):
                    backup.return_value.name=str(mirror)
                    with self.assertRaises(ValueError):
                        materialize(src,out)

    def test_filtered_archive(self):
        name = sha256(b"image").hexdigest() + ".jpg"
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as tar:
            for path in ["repo/media/"+name, "repo/../../other", "repo/media/unlisted"]:
                info = tarfile.TarInfo(path)
                info.size = 5
                tar.addfile(info, io.BytesIO(b"image"))
        stream.seek(0)
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            unpack(stream, {name}, output)
            self.assertEqual(list(output.iterdir()),[output/name])
