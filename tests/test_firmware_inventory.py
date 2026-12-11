import os
import hashlib
import tempfile
import unittest
import wave
from pathlib import Path
from tiri_parrot.firmware_inventory import inventory

class InventoryTests(unittest.TestCase):
    def test_archive_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sample.plf"
            p.write_bytes(b"PLF synthetic fixture")
            result = inventory(archive=p)
            self.assertEqual(result["archive"]["sha256"], hashlib.sha256(p.read_bytes()).hexdigest())
            self.assertEqual(result["candidates"], [])

    def test_assets_utilities_and_wav(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with wave.open(str(root / "chirp.wav"), "wb") as f:
                f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                f.writeframes(b"\x00\x00" * 8)
            (root / "aplay").write_bytes(b"not an executable")
            (root / "libasound.so.2").touch()
            (root / "ignore.txt").touch()
            items = {x["path"]: x for x in inventory(root=root)["candidates"]}
            self.assertEqual(set(items), {"chirp.wav", "aplay", "libasound.so.2"})
            self.assertEqual(items["chirp.wav"]["wav"]["rate"], 16000)

    def test_invalid_wav(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "bad.wav").write_bytes(b"bad")
            result = inventory(root=root)
            self.assertIsNone(result["candidates"][0]["wav"])
            self.assertTrue(result["warnings"])

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_windows_junction(self):
        import _winapi
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "root"
            root.mkdir()
            outside = Path(d) / "outside"
            outside.mkdir()
            (outside / "external.wav").touch()
            junction = root / "linked"
            _winapi.CreateJunction(str(outside), str(junction))
            self.assertEqual(inventory(root=root)["candidates"], [])
            with self.assertRaises(ValueError):
                inventory(root=junction)

    def test_no_symlink_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "root"
            root.mkdir()
            outside = Path(d) / "outside"
            outside.mkdir()
            (outside / "secret.wav").touch()
            try:
                (root / "linked").symlink_to(outside, target_is_directory=True)
                (root / "secret.wav").symlink_to(outside / "secret.wav")
            except OSError:
                self.skipTest("symlinks unavailable")
            self.assertEqual(inventory(root=root)["candidates"], [])
            with self.assertRaises(ValueError):
                inventory(archive=root / "secret.wav")

if __name__ == "__main__":
    unittest.main()
