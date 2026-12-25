# YouTube Downloader Plus

A small desktop GUI for saving individual videos you created or have explicit permission to download. Built with Qt for Python (PySide6), yt-dlp and FFmpeg. This is an independent project and is not affiliated with YouTube.

## Features

- Link analysis before download, showing the actual compatible MP4 resolutions (including 144p, 240p and 360p where provided).
- MP3 audio conversion targeting 192 kbps.
- Combined video/audio transfer progress, downloaded/total/remaining MB, speed and estimated time remaining; final file verification.
- A selectable destination, resumable partial downloads where supported, and cooperative cancellation.
- No account credentials, browser cookies, or access-control bypass features.

Paste a link and click **Analyze link**. Select an available quality, then click **Start download**. The app rechecks the source when a download starts and can use a different compatible stream at the same selected dimensions and frame rate. It does not upscale or silently fall back to another resolution. Formats can be advertised but unavailable because of source restrictions; those requests may still fail. Transfer sizes are marked approximate when estimated, and unknown when the source does not report enough information. MP3 and merged output sizes can differ from transfer sizes. Cancelling may take until the current network or processing step ends. Speed depends on the server and connection. The application has no fixed maximum duration or file size for completed media. Large downloads require sufficient free disk space (including temporary files for merging/conversion), a compatible filesystem, reliable connectivity, and a source that makes the requested stream available.

## Installation

Use Python 3.11 for the build and tests. Install FFmpeg and ffprobe on your PATH. On macOS, the app also checks common Homebrew locations. For media sources supported by yt-dlp, follow its [dependency documentation](https://github.com/yt-dlp/yt-dlp#dependencies). A supported JavaScript runtime may be needed for some YouTube formats.

Create and activate a virtual environment:

```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

FFmpeg installation examples:

- Windows: install FFmpeg and ffprobe using a trusted distribution and add the bin folder to PATH.
- macOS: `brew install ffmpeg`
- Debian/Ubuntu: `sudo apt install ffmpeg`

## Development and testing

```sh
python -m unittest -v test_downloader
python app.py --smoke-test
```

For a headless environment, set `QT_QPA_PLATFORM=offscreen` before running the tests.

```sh
python -m pip install pyinstaller
pyinstaller --noconfirm --windowed --name "YouTube Downloader Plus" app.py
```

GitHub Actions checks the source and builds the app separately for Windows, macOS and Linux. Download the matching archive from the workflow run. These builds still require external media tools; macOS builds are unsigned and Linux builds depend on system compatibility. Native testing and feedback are welcome.

## Contributing

Open an issue describing the problem, platform, application version and steps to reproduce. Include a redacted error log and use only sources you have permission to save. For changes, open a pull request with tests where appropriate.

## License and authorized use

The application source uses the MIT license. Third-party dependencies have their own licenses; consult their upstream projects. Download or convert only material you own or have permission to save and comply with platform terms and applicable law. Do not use this project to bypass DRM, paywalls or access controls.
