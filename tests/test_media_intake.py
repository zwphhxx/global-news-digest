import hashlib
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import media_intake as intake


class Intake(TestCase):
    def test_verified_release_and_recovery(self):
        data = b"frozen"
        name = hashlib.sha256(data).hexdigest()+".webp"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / name
            image.write_bytes(data)
            with patch.dict("os.environ", GND_MEDIA_INTAKE="release"), patch("subprocess.run") as gh, \
                    patch("media_intake.urlopen", return_value=BytesIO(data)):
                gh.return_value.returncode = 0
                intake.record(root, intake.publish([image]))
                self.assertIn("upload", gh.call_args.args[0])
            with self.assertRaises(ValueError):
                intake.hydrate(root, lambda _: b"damaged")
            intake.hydrate(root, lambda _: data)
            self.assertEqual(data, (root / "media" / name).read_bytes())
            intake.hydrate(root, lambda _: self.fail("local copy should be reused"))

    def test_untrusted_key_and_fallback(self):
        with self.assertRaises(ValueError):
            intake.read_copy("../untrusted")
        data = b"photo"
        name = hashlib.sha256(data).hexdigest()+".jpg"
        def fetch(url, timeout):
            return BytesIO(data if "/releases/download/" in url else b"invalid")
        self.assertEqual(intake.read_copy(name, fetch), data)
