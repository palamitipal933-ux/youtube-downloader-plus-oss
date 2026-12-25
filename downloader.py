"""Download one authorized item and verify the final file before reporting success."""

import os
import shutil
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import yt_dlp
from PySide6.QtCore import QThread, Signal

QUALITY = {
    "Best available": None,
    "4K (2160p)": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}


def validate_url(url):
    try:
        parts = urlsplit(url)
        valid = (
            parts.scheme in ("http", "https")
            and parts.hostname
            and parts.username is None
            and parts.port != 0
            and not any(c.isspace() or ord(c) < 32 for c in url)
            and "\\" not in url
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Paste a valid HTTP or HTTPS video link without login details.")


def output_folder(value):
    if not value.strip():
        raise ValueError("Choose a download folder.")
    try:
        folder = Path(value).expanduser().resolve()
        folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=folder):
            pass
        return folder
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("Choose a writable folder. " + str(exc)) from exc


def find_tool(name):
    """Finder launches apps with a smaller PATH than the user's shell."""
    path = os.environ.get("PATH", os.defpath)
    if sys.platform == "darwin":
        path += os.pathsep + "/opt/homebrew/bin:/usr/local/bin"
        if name == "deno":
            path += os.pathsep + str(Path.home() / ".deno/bin")
    return shutil.which(name, path=path)


def media_options(audio, quality):
    if audio:
        return {
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
    height = QUALITY[quality]
    cap = f"[height<={height}]" if height else ""
    # A merge setting alone has no effect on a single, already muxed file.
    return {
        "format": f"bestvideo{cap}[ext=mp4]+bestaudio[ext=m4a]/best{cap}[ext=mp4]",
        "merge_output_format": "mp4",
    }


class SingleVideoDL(yt_dlp.YoutubeDL):
    def process_ie_result(self, ie_result, *args, **kwargs):
        # noplaylist alone does not prevent a playlist-only URL from expanding.
        if ie_result.get("_type") in {"playlist", "multi_video"}:
            raise ValueError("Choose one video instead of a channel or playlist.")
        return super().process_ie_result(ie_result, *args, **kwargs)


class Cancelled(Exception):
    pass


class DownloadWorker(QThread):
    progress = Signal(int, str)
    message = Signal(str)

    def __init__(self, url, folder, audio, quality, fast):
        super().__init__()
        self.url = url.strip()
        self.folder = folder
        self.audio = audio
        self.quality = quality
        self.fast = fast
        self.result = (False, "Download stopped.")

    def run(self):
        try:
            out = self.download()
            self.result = (True, f"File ready: {out}")
        except Cancelled:
            self.result = (False, "Cancelled. Restart to resume where supported.")
        except Exception as exc:
            detail = str(exc)
            if "Requested format is not available" in detail and not self.audio:
                detail = "No compatible MP4 at this quality. Try Best available or another source."
            self.result = (False, f"Download failed: {detail}")

    def check_cancelled(self):
        if self.isInterruptionRequested():
            raise Cancelled

    def download(self):
        validate_url(self.url)
        self.check_cancelled()
        ffmpeg = find_tool("ffmpeg")
        if not ffmpeg or not find_tool("ffprobe"):
            raise RuntimeError("Install FFmpeg with ffprobe and make both available on PATH.")
        folder = output_folder(self.folder)
        files = []
        # Separate audio intermediates from any existing video with the same ID.
        suffix = " [audio]" if self.audio else ""
        opts = {
            **media_options(self.audio, self.quality),
            "paths": {"home": str(folder)},
            "outtmpl": "%(title).150B [%(id).48B]" + suffix + ".%(ext)s",
            "noplaylist": True,
            "overwrites": False,
            "continuedl": True,
            "retries": 5,
            "fragment_retries": 5,
            "skip_unavailable_fragments": False,
            "socket_timeout": 20,
            "concurrent_fragment_downloads": 8 if self.fast else 1,
            "windowsfilenames": True,
            "ffmpeg_location": ffmpeg,
            "progress_hooks": [self.hook],
            "post_hooks": [files.append],
            "quiet": True,
            "noprogress": True,
        }
        deno = find_tool("deno")
        if deno:
            opts["js_runtimes"] = {"deno": {"path": deno}}
        else:
            self.message.emit("Deno was not found. Some YouTube formats may be unavailable.")
        self.message.emit("Checking available formats…")
        with SingleVideoDL(opts) as ydl:
            code = ydl.download([self.url])
        if code:
            raise RuntimeError(f"yt-dlp exited with status {code}.")
        if len(files) != 1:
            raise RuntimeError("No single output file was confirmed.")
        target = Path(files[0]).resolve()
        ext = ".mp3" if self.audio else ".mp4"
        if (target.parent != folder or target.suffix.lower() != ext
                or not target.is_file() or not target.stat().st_size):
            raise RuntimeError(f"Could not verify the final {ext} file in the chosen folder.")
        return target

    def hook(self, data):
        self.check_cancelled()
        if data.get("status") == "finished":
            self.progress.emit(-1, "Stream received. Preparing output…")
            return
        if data.get("status") != "downloading":
            return
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        done = data.get("downloaded_bytes") or 0
        pct = min(99, max(0, int(done * 100 / total))) if total and total > 0 else -1
        info = data.get("info_dict") or {}
        label = "Audio" if info.get("vcodec") == "none" else "Video"
        details = [f"{label} stream"]
        if pct >= 0:
            details.append(f"{pct}%")
        if data.get("speed"):
            details.append(f"{data['speed'] / 1048576:.2f} MiB/s")
        if data.get("eta") is not None:
            details.append(f"ETA {int(data['eta'])} s")
        self.progress.emit(pct, "  •  ".join(details))
