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
from downloader import Choice, DownloadWorker, SingleVideoDL, available_choices, media_options, output_folder, select_current_format, validate_url


VIDEO = Choice("720p", (("22", 100, False),))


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

    def test_available_resolutions_and_audio(self):
        formats = [{"format_id": str(h), "height": h, "width": h * 16 // 9,
                    "ext": "mp4", "vcodec": "h264", "acodec": "none", "filesize": h * 100}
                   for h in (144, 240, 360, 480, 720)]
        formats.append({"format_id": "audio", "ext": "m4a", "vcodec": "none",
                        "acodec": "aac", "filesize": 1000})
        video, audio = available_choices({"formats": formats})
        self.assertEqual([c.label.split()[0] for c in video], ["720p", "480p", "360p", "240p", "144p"])
        self.assertEqual(media_options(video[2])["format"], "best*[format_id=360]+best*[format_id=audio]")
        self.assertEqual(video[2].size, 37000)
        self.assertEqual(media_options(audio)["postprocessors"][0]["preferredquality"], "192")

    def test_current_format_changes_without_downgrading(self):
        def v(sid, height=1080, **extra):
            return dict(format_id=sid, url="https://example.com/video", height=height, width=height * 16 // 9,
                        ext="mp4", vcodec="h264", acodec="none", fps=30, **extra)
        def a(sid):
            return dict(format_id=sid, url="https://example.com/audio", ext="m4a", vcodec="none", acodec="aac")
        original = [v("137"), a("140")]
        choice = available_choices({"formats": original})[0][0]
        current = [v("136", 720), v("different"), a("new-audio")]
        with SingleVideoDL({"quiet": True}) as ydl:
            ctx = {"formats": current, "has_merged_format": False, "incomplete_formats": False}
            picked = list(select_current_format(ydl, ctx, choice))
            self.assertEqual(picked[0][0]["format_id"], "different+new-audio")
            ctx["formats"] = [v("136", 720), a("140")]
            self.assertEqual(list(select_current_format(ydl, ctx, choice)), [])

    def test_unavailable_preferred_variant_falls_back(self):
        formats = [
            dict(format_id="low", ext="mp4", vcodec="h264", acodec="aac", height=720, width=1280),
            dict(format_id="alternative", ext="mp4", vcodec="h264", acodec="aac", height=1080, width=1920),
            dict(format_id="preferred", ext="mp4", vcodec="h264", acodec="aac", height=1080, width=1920),
        ]
        choice = available_choices({"formats": formats})[0][0]
        def checked(self, candidates, **kwargs):
            yield from (f for f in candidates if f["format_id"] != "preferred")
        with SingleVideoDL({"quiet": True, "check_formats": "selected"}) as ydl, patch.object(SingleVideoDL, "_check_formats", checked):
            ctx = {"formats": formats, "has_merged_format": True, "incomplete_formats": False}
            self.assertEqual(list(select_current_format(ydl, ctx, choice))[0][0]["format_id"], "alternative")

    def test_unknown_and_estimated_sizes(self):
        video, _ = available_choices({"formats": [{"format_id": "mp4", "ext": "mp4"}]})
        self.assertIsNone(video[0].size)
        self.assertIn("unknown", video[0].label)
        video, _ = available_choices({"duration": 10, "formats": [
            {"format_id": "mp4", "ext": "mp4", "height": 720, "tbr": 800}]})
        self.assertEqual(video[0].size, 1000000)
        self.assertTrue(video[0].estimated)

    def test_playlist_rejected(self):
        with SingleVideoDL({"quiet": True}) as ydl:
            with self.assertRaises(ValueError):
                ydl.process_ie_result({"_type": "playlist", "entries": []})

    @patch("downloader.find_tool", return_value="/example/bin/tool")
    def test_bad_return_code(self, _):
        with tempfile.TemporaryDirectory() as tmp, patch.object(SingleVideoDL, "download", return_value=1):
            job = DownloadWorker("https://example.com/a", tmp, VIDEO, False)
            # The fake tool paths are supplied to an otherwise real yt-dlp instance.
            job.run()
            self.assertFalse(job.result[0])
            self.assertIn("status 1", job.result[1])

    @patch("downloader.find_tool", return_value=None)
    def test_missing_ffmpeg(self, _):
        job = DownloadWorker("https://example.com/a", ".", VIDEO, False)
        job.run()
        self.assertFalse(job.result[0])
        self.assertIn("FFmpeg", job.result[1])

    @patch("downloader.find_tool", return_value="/example/bin/tool")
    def test_no_output_is_failure(self, _):
        with tempfile.TemporaryDirectory() as tmp, patch.object(SingleVideoDL, "download", return_value=0):
            job = DownloadWorker("https://example.com/a", tmp, VIDEO, False)
            job.run()
            self.assertFalse(job.result[0])
            self.assertIn("output file", job.result[1])

    def test_progress_aggregates_streams(self):
        choice = Choice("720p", (("v", 80, False), ("a", 20, False)))
        job = DownloadWorker("https://example.com/a", ".", choice, False)
        result = []
        job.progress.connect(lambda percent, status, stats: result.append(percent))
        job.hook({"status": "downloading", "info_dict": {"format_id": "v"}, "downloaded_bytes": 40})
        job.hook({"status": "finished", "info_dict": {"format_id": "v"}, "total_bytes": 80})
        job.hook({"status": "downloading", "info_dict": {"format_id": "a"}, "downloaded_bytes": 10})
        job.hook({"status": "finished", "info_dict": {"format_id": "a"}, "total_bytes": 20})
        self.assertEqual(result, [40, 80, 90, 99])

    def test_long_large_media_has_no_artificial_limit(self):
        # Exercise a 12-hour 125 GB input without allocating a giant file.
        total = 125_000_000_000
        info = {"duration": 12 * 3600, "formats": [
            {"format_id": "long", "ext": "mp4", "height": 1080, "width": 1920,
             "vcodec": "h264", "acodec": "aac", "filesize": total}]}
        choice = available_choices(info)[0][0]
        self.assertEqual(choice.size, total)
        job = DownloadWorker("https://example.com/long", ".", choice, False)
        result = []
        job.progress.connect(lambda percent, status, stats: result.append((percent, stats)))
        job.hook({"status": "downloading", "downloaded_bytes": total // 2,
                  "total_bytes": total, "info_dict": {"format_id": "long"}})
        self.assertEqual(result[0][0], 50)
        self.assertIn("125,000.00 MB", result[0][1])
        self.assertIn("62,500.00 MB", result[0][1])

    def test_unknown_progress(self):
        job = DownloadWorker("https://example.com/a", ".", Choice("unknown", (("v", None, True),)), False)
        result = []
        job.progress.connect(lambda percent, status, stats: result.append((percent, stats)))
        job.hook({"status": "downloading", "downloaded_bytes": 1000000})
        self.assertEqual(result[0][0], -1)
        self.assertIn("1.00 MB", result[0][1])
        self.assertIn("Unknown", result[0][1])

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
        window.analyzed_url = window.url.text()
        window.video_choices = [VIDEO]
        window.update_mode()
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

    def test_url_change_invalidates_selection(self):
        window = Window()
        window.url.setText("https://example.com/a")
        window.analyzed_url = window.url.text()
        window.video_choices = [VIDEO]
        window.update_mode()
        self.assertTrue(window.start.isEnabled())
        window.url.setText("https://example.com/b")
        self.assertFalse(window.start.isEnabled())
        self.assertEqual(window.quality.count(), 0)
        window.close()

    def test_window_validation(self):
        window = Window()
        window.analyze_link()
        self.assertIsNone(window.worker)
        self.assertIn("valid HTTP", window.status.text())
        window.kind.setCurrentIndex(1)
        self.assertFalse(window.quality.isEnabled())
        window.close()


if __name__ == "__main__":
    unittest.main()
