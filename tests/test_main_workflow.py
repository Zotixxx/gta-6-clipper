import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


class MoveClipsToPendingTests(unittest.TestCase):
    def test_moves_generated_clips_but_leaves_source_and_intermediates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "output" / "stream"
            clips = output / "clips_auto_crop_captioned"
            clips.mkdir(parents=True)
            source = output / "video.mp4"
            source.write_bytes(b"source")
            caption_video = output / "captions" / "preview.mp4"
            caption_video.parent.mkdir()
            caption_video.write_bytes(b"intermediate")
            generated = clips / "001_highlight.mp4"
            generated.write_bytes(b"clip")
            partial = clips / ".002.tmp.mp4"
            partial.write_bytes(b"partial")

            config = {
                "clipper": {"output_root": "output"},
                "upload": {"pending_folder": "videos/pending"},
            }
            with patch.object(main, "ROOT", root):
                moved = main.move_clips_to_pending(config)

            self.assertEqual([path.name for path in moved], ["001_highlight.mp4"])
            self.assertTrue((root / "videos" / "pending" / generated.name).is_file())
            self.assertTrue(source.is_file())
            self.assertTrue(caption_video.is_file())
            self.assertTrue(partial.is_file())


if __name__ == "__main__":
    unittest.main()
