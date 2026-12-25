"""Download one authorized item and verify the final file before reporting success."""

import os
import re
from dataclasses import dataclass
import shutil
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import yt_dlp
from PySide6.QtCore import QThread, Signal

@dataclass(frozen=True)
class Choice:
    label: str
    streams: tuple
    audio: bool = False
    dimensions: tuple = (None, None)
    fps: float | None = None

    @property
    def selector(self):
        return "+".join(f"best*[format_id={stream[0]}]" for stream in self.streams)

    @property
    def size(self):
        return sum(s[1] for s in self.streams) if all(s[1] for s in self.streams) else None

    @property
    def estimated(self):
        return any(s[2] for s in self.streams)


def byte_label(size, estimated=False):
    if size is None:
        return "Unknown"
    return ("~" if estimated else "") + f"{size / 1_000_000:,.2f} MB"


def stream_size(fmt, duration):
    if fmt.get("filesize"):
        return fmt["format_id"], max(1, int(fmt["filesize"])), False
    size = fmt.get("filesize_approx")
    if not size and duration and fmt.get("tbr"):
        size = duration * fmt["tbr"] * 1000 / 8
    return fmt["format_id"], max(1, int(size)) if size else None, True


def format_candidates(info):
    """Return ranked variants, including alternatives at the same resolution."""
    formats = info.get("formats") or [info]
    formats = [f for f in formats if not f.get("has_drm") and f.get("__working") is not False
               and re.fullmatch(r"[A-Za-z0-9_.-]+", str(f.get("format_id", "")))]
    duration = info.get("duration")
    audio = [f for f in formats if f.get("acodec") not in (None, "none")]
    audio_only = [f for f in audio if f.get("vcodec") == "none"]
    m4a = [f for f in audio_only if f.get("ext") == "m4a"]
    video = []
    for f in formats:
        if f.get("ext") != "mp4" or f.get("vcodec") == "none":
            continue
        separate = f.get("acodec") == "none"
        if separate and audio and not m4a:
            continue
        variants = [(stream_size(f, duration),)]
        if separate and m4a:
            variants = [(stream_size(f, duration), stream_size(a, duration)) for a in m4a]
        height, width = f.get("height"), f.get("width")
        resolution = min(height, width) if height and width else height
        # Use source dimensions for unusual and portrait videos.
        label = f"{resolution}p" if resolution else "Source quality (resolution unknown)"
        if width and height:
            label += f" · {width}×{height}"
        if f.get("fps") and f["fps"] > 30:
            label += f" · {f['fps']:g} fps"
        if separate and not audio:
            label += " · no audio"
        video.extend((resolution, Choice(label, streams, False, (width, height), f.get("fps")))
                     for streams in variants)
    # Generic direct links may omit codec metadata entirely.
    unknown_audio = [f for f in formats if f.get("acodec") is None
                     and f.get("ext") in {"mp4", "webm", "m4a", "mp3", "ogg", "wav"}]
    candidates = audio or unknown_audio
    # Prefer audio-only streams over muxed sources for audio conversion.
    if audio_only:
        candidates = [f for f in audio if f not in audio_only] + audio_only
    audio_choices = [Choice("MP3 · 192 kbps target" + (" · audio unverified" if not audio else ""),
                            (stream_size(f, duration),), True) for f in candidates]
    return video, audio_choices


def available_choices(info):
    """Show one preferred compatible variant per source resolution."""
    candidates, audio = format_candidates(info)
    video = dict(candidates)
    return [video[h] for h in sorted(video, key=lambda h: h or 0, reverse=True)], audio[-1] if audio else None


def select_current_format(ydl, ctx, choice):
    """Resolve against current metadata and try equivalent variants, not a lower quality."""
    video, audio = format_candidates({"formats": ctx["formats"]})
    candidates = audio if choice.audio else [
        c for _, c in video
        if c.dimensions == choice.dimensions and (choice.fps is None or c.fps == choice.fps)
    ]
    # Prefer the original selection, then other variants with the same dimensions and FPS.
    ordered = [c for c in reversed(candidates) if c.selector == choice.selector]
    ordered += [c for c in reversed(candidates) if c.selector != choice.selector]
    for candidate in ordered:
        for selected in ydl.build_format_selector(candidate.selector)(ctx):
            yield selected, candidate
            return




def common_options():
    opts = {"noplaylist": True, "socket_timeout": 20, "quiet": True, "noprogress": True}
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    deno = find_tool("deno")
    if deno:
        opts["js_runtimes"] = {"deno": {"path": deno}}
    return opts


def safe_error(exc):
    # Do not put signed media URLs or query tokens in the GUI log.
    return re.sub(r"https?://[^\s]+", "[URL redacted]", str(exc))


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


def media_options(choice):
    opts = {"format": choice.selector}
    if choice.audio:
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    else:
        opts["merge_output_format"] = "mp4"
    return opts


class SingleVideoDL(yt_dlp.YoutubeDL):
    def process_ie_result(self, ie_result, *args, **kwargs):
        # noplaylist alone does not prevent a playlist-only URL from expanding.
        if ie_result.get("_type") in {"playlist", "multi_video"}:
            raise ValueError("Choose one video instead of a channel or playlist.")
        return super().process_ie_result(ie_result, *args, **kwargs)


class Cancelled(Exception):
    pass


class AnalyzeWorker(QThread):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.result = (False, "Analysis stopped.")

    def run(self):
        try:
            validate_url(self.url)
            with SingleVideoDL({**common_options(), "simulate": "list_only"}) as ydl:
                info = ydl.extract_info(self.url, download=False)
            if self.isInterruptionRequested():
                raise Cancelled
            if info.get("is_live"):
                raise ValueError("Live streams are not supported. Wait for the completed video.")
            video, audio = available_choices(info)
            if not video and not audio:
                raise ValueError("No compatible downloadable MP4 or audio formats were found.")
            self.result = (True, (info.get("title") or "Untitled", video, audio))
        except Cancelled:
            self.result = (False, "Analysis cancelled.")
        except Exception as exc:
            self.result = (False, f"Analysis failed: {safe_error(exc)}")


class DownloadWorker(QThread):
    progress = Signal(int, str, str)
    message = Signal(str)

    def __init__(self, url, folder, choice, fast):
        super().__init__()
        self.url = url.strip()
        self.folder = folder
        self.choice = choice
        self.fast = fast
        self.result = (False, "Download stopped.")
        self.streams = {sid: [0, size, estimate, False] for sid, size, estimate in choice.streams}
        self.output_size = None

    def run(self):
        try:
            out = self.download()
            self.output_size = out.stat().st_size
            self.result = (True, f"File ready: {out}")
        except Cancelled:
            self.result = (False, "Cancelled. Restart to resume where supported.")
        except Exception as exc:
            detail = safe_error(exc)
            if "Requested format is not available" in detail:
                detail = ("No usable variant of the selected quality is currently available. "
                          "The source may restrict downloads or have changed; analyze again.")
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
        suffix = " [audio]" if self.choice.audio else " [%(format_id)s]"
        def select_format(ctx):
            self.check_cancelled()
            for selected, current in select_current_format(ydl, ctx, self.choice):
                self.check_cancelled()
                previous = self.streams
                self.streams = {
                    sid: [0, size or previous.get(sid, [0, None])[1], estimate, False]
                    for sid, size, estimate in current.streams
                }
                if current.selector != self.choice.selector:
                    self.message.emit("Using another available stream at the same selected quality.")
                yield selected

        opts = {
            **common_options(),
            **media_options(self.choice),
            "format": select_format,
            "check_formats": "selected",
            "paths": {"home": str(folder)},
            "outtmpl": "%(title).150B [%(id).48B]" + suffix + ".%(ext)s",
            "overwrites": False,
            "continuedl": True,
            "retries": 5,
            "fragment_retries": 5,
            "skip_unavailable_fragments": False,
            "concurrent_fragment_downloads": 8 if self.fast else 1,
            "windowsfilenames": True,
            "ffmpeg_location": ffmpeg,
            "progress_hooks": [self.hook],
            "post_hooks": [files.append],
        }
        self.message.emit("Checking current formats and downloading the selected quality…")
        with SingleVideoDL(opts) as ydl:
            code = ydl.download([self.url])
        self.check_cancelled()
        if code:
            raise RuntimeError(f"yt-dlp exited with status {code}.")
        if len(files) != 1:
            raise RuntimeError("No single output file was confirmed.")
        target = Path(files[0]).resolve()
        ext = ".mp3" if self.choice.audio else ".mp4"
        if (target.parent != folder or target.suffix.lower() != ext
                or not target.is_file() or not target.stat().st_size):
            raise RuntimeError(f"Could not verify the final {ext} file in the chosen folder.")
        return target

    def hook(self, data):
        self.check_cancelled()
        state = data.get("status")
        if state not in ("downloading", "finished"):
            return
        info = data.get("info_dict") or {}
        sid = str(info.get("format_id", ""))
        if sid not in self.streams:
            if len(self.streams) != 1:
                return
            sid = next(iter(self.streams))
        stream = self.streams[sid]
        if data.get("downloaded_bytes") is not None:
            stream[0] = max(0, data["downloaded_bytes"])
        exact, estimate = data.get("total_bytes"), data.get("total_bytes_estimate")
        if exact or estimate:
            stream[1], stream[2] = exact or estimate, not bool(exact)
        if state == "finished":
            stream[0] = max(stream[0], exact or 0)
            if stream[0]:
                stream[1], stream[2] = stream[0], False
            stream[3] = True
        done = sum(s[0] for s in self.streams.values())
        known = all(s[1] for s in self.streams.values())
        total = sum(max(s[0], s[1]) for s in self.streams.values()) if known else None
        approx = any(s[2] for s in self.streams.values())
        remaining = max(0, total - done) if total is not None else None
        pct = min(99, int(done * 100 / total)) if total else -1
        stats = (f"Downloaded: {byte_label(done)}   |   Total: {byte_label(total, approx)}"
                 f"   |   Remaining: {byte_label(remaining, approx)}")
        speed = data.get("speed")
        if all(s[3] for s in self.streams.values()):
            status = "Transfer finished · preparing output…"
        elif state == "finished":
            status = "Stream received · waiting for next stream…"
        else:
            status = "Downloading"
            if speed:
                status += f" · {byte_label(speed)}/s"
                if remaining is not None:
                    status += f" · ETA {int(remaining / speed)} s"
            elif data.get("eta") is not None:
                status += f" · Stream ETA {int(data['eta'])} s"
        self.progress.emit(pct, status, stats)
