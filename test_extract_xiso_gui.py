import subprocess
import tempfile
import unittest
from pathlib import Path

from extract_xiso_gui import find_7zip, unpack_image


SEVEN_ZIP = find_7zip()


@unittest.skipUnless(SEVEN_ZIP, "7-Zip is required")
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def archive(self, filenames):
        for filename in filenames:
            path = self.root / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"sample image")
        archive = self.root / "game.7z"
        subprocess.run(
            [SEVEN_ZIP, "a", "-bd", str(archive), *filenames],
            cwd=self.root, stdout=subprocess.DEVNULL, check=True,
        )
        return archive

    def test_extracts_only_nested_iso(self):
        archive = self.archive(["nested/game.iso", "readme.txt"])
        output = self.root / "output"
        output.mkdir()
        image = unpack_image(archive, output, SEVEN_ZIP)
        self.assertEqual(image.read_bytes(), b"sample image")
        self.assertEqual(list(output.iterdir()), [image])

    def test_rejects_multiple_isos(self):
        archive = self.archive(["game.iso", "other.iso"])
        with self.assertRaisesRegex(RuntimeError, "found 2"):
            unpack_image(archive, self.root, SEVEN_ZIP)

    def test_rejects_archive_without_iso(self):
        archive = self.archive(["readme.txt"])
        with self.assertRaisesRegex(RuntimeError, "found 0"):
            unpack_image(archive, self.root, SEVEN_ZIP)


if __name__ == "__main__":
    unittest.main()
