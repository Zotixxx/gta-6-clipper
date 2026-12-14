import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


class QueueClipsToPendingTests(unittest.TestCase):
    def test_queues_generated_clips_once_and_retains_render_cache(self):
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
                "upload": {
                    "pending_folder": "videos/pending",
                    "uploaded_folder": "videos/uploaded",
                },
            }
            with patch.object(main, "ROOT", root):
                queued = main.queue_clips_to_pending(config)
                duplicate_queue = main.queue_clips_to_pending(config)

            self.assertEqual([path.name for path in queued], ["001_highlight.mp4"])
            self.assertEqual(duplicate_queue, [])
            self.assertTrue((root / "videos" / "pending" / generated.name).is_file())
            self.assertTrue(generated.is_file())
            self.assertFalse((root / "videos" / "pending" / "001_highlight_1.mp4").exists())
            self.assertTrue(source.is_file())
            self.assertTrue(caption_video.is_file())
            self.assertTrue(partial.is_file())

    def test_does_not_requeue_a_clip_that_is_already_uploaded(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            clips = root / "output" / "stream" / "clips_crop_plain"
            clips.mkdir(parents=True)
            generated = clips / "001_highlight.mp4"
            generated.write_bytes(b"clip")
            uploaded = root / "videos" / "uploaded"
            uploaded.mkdir(parents=True)
            (uploaded / generated.name).write_bytes(b"clip")

            config = {
                "clipper": {"output_root": "output"},
                "upload": {
                    "pending_folder": "videos/pending",
                    "uploaded_folder": "videos/uploaded",
                },
            }
            with patch.object(main, "ROOT", root):
                queued = main.queue_clips_to_pending(config)

            self.assertEqual(queued, [])
            self.assertFalse((root / "videos" / "pending" / generated.name).exists())
            self.assertTrue(generated.is_file())


class ExistingPendingQueueTests(unittest.TestCase):
    def test_existing_pending_clips_still_enable_scheduler_when_no_new_clips(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            pending = root / "videos" / "pending"
            pending.mkdir(parents=True)
            (pending / "001_existing.mp4").write_bytes(b"clip")
            config = {
                "upload": {
                    "pending_folder": "videos/pending",
                    "interval_hours": 1,
                },
                "scheduler": {"task_name": "Uploader"},
            }

            with patch.object(main, "ROOT", root), \
                    patch.object(main, "load_config", return_value=config), \
                    patch.object(main, "run_clipper", return_value=0), \
                    patch.object(main, "queue_clips_to_pending", return_value=[]), \
                    patch.object(sys, "argv", ["main.py", "stream-url"]), \
                    patch("uploader.scheduler.enable_scheduler", return_value=(True, "")) as enable, \
                    patch("uploader.scheduler.disable_scheduler", return_value=(True, "")), \
                    patch("uploader.scheduler.is_enabled", return_value=False):
                result = main.main()

            self.assertEqual(result, 0)
            enable.assert_called_once_with("Uploader", interval_hours=1)


if __name__ == "__main__":
    unittest.main()
