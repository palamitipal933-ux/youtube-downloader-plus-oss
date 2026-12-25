"""Offline tests: no access to third-party media or network required."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from app import Window
from downloader import DownloadWorker, SingleVideoDL, find_tool, media_options, output_folder, validate_url


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_url_validation(self):
        validate_url("https://example.com/video")
        for url in ("", "file:///tmp/a", "ftp://example.com/a", "https://", "https://user:pass@example.com/a", "https://example.com:bad", "https://example.com/a b"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_url(url)

    def test_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(output_folder(str(Path(tmp) / "out")), Path(tmp).resolve() / "out")
            file = Path(tmp) / "file"
            file.touch()
            with self.assertRaises(ValueError):
                output_folder(str(file))

    def test_format_caps_and_audio(self):
        self.assertIn("height<=720", media_options(False, "720p")["format"])
        self.assertNotIn("/best/", media_options(False, "720p")["format"])
        self.assertNotIn("height<=", media_options(False, "Best available")["format"])
        self.assertEqual(media_options(True, "720p")["postprocessors"][0]["preferredcodec"], "mp3")

    def test_playlist_rejected(self):
        with SingleVideoDL({"quiet": True}) as ydl:
            with self.assertRaises(ValueError):
                ydl.process_ie_result({"_type": "playlist", "entries": []})

    @patch("downloader.find_tool", return_value="/example/bin/tool")
    def test_bad_return_code(self, _):
        with tempfile.TemporaryDirectory() as tmp, patch.object(SingleVideoDL, "download", return_value=1):
            job = DownloadWorker("https://example.com/a", tmp, False, "720p", False)
            # The fake tool paths are supplied to an otherwise real yt-dlp instance.
            job.run()
            self.assertFalse(job.result[0])
            self.assertIn("status 1", job.result[1])

    @patch("downloader.find_tool", return_value=None)
    def test_missing_ffmpeg(self, _):
        job = DownloadWorker("https://example.com/a", ".", False, "720p", False)
        job.run()
        self.assertFalse(job.result[0])
        self.assertIn("FFmpeg", job.result[1])

    @patch("downloader.find_tool", return_value="/example/bin/tool")
    def test_no_output_is_failure(self, _):
        with tempfile.TemporaryDirectory() as tmp, patch.object(SingleVideoDL, "download", return_value=0):
            job = DownloadWorker("https://example.com/a", tmp, False, "720p", False)
            job.run()
            self.assertFalse(job.result[0])
            self.assertIn("output file", job.result[1])

    def test_progress_clamped(self):
        job = DownloadWorker("https://example.com/a", ".", False, "720p", False)
        result = []
        job.progress.connect(lambda percent, status: result.append(percent))
        job.hook({"status": "downloading", "downloaded_bytes": 120, "total_bytes_estimate": 100})
        job.hook({"status": "downloading", "downloaded_bytes": 12})
        job.hook({"status": "finished"})
        self.assertEqual(result, [99, -1, -1])

    def test_cancel_and_close(self):
        import time

        def wait_until_cancelled(job):
            for _ in range(100):
                job.check_cancelled()
                time.sleep(0.01)
            raise RuntimeError("Cancellation was not requested")

        window = Window()
        window.show()
        window.url.setText("https://example.com/a")
        with patch.object(DownloadWorker, "download", wait_until_cancelled):
            window.start_download()
            self.assertIsNotNone(window.worker)
            self.assertFalse(window.start.isEnabled())
            window.close()
            for _ in range(100):
                if window.worker is None:
                    break
                QTest.qWait(20)
            self.assertIsNone(window.worker)
            self.assertFalse(window.isVisible())
            self.assertIn("Cancelled", window.log.toPlainText())

    def test_window_validation(self):
        window = Window()
        window.start_download()
        self.assertIsNone(window.worker)
        self.assertIn("valid HTTP", window.status.text())
        window.kind.setCurrentIndex(1)
        self.assertFalse(window.quality.isEnabled())
        window.close()


if __name__ == "__main__":
    unittest.main()
