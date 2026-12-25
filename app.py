"""Desktop interface for YouTube Downloader Plus."""
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QStandardPaths
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from downloader import AnalyzeWorker, DownloadWorker, byte_label, validate_url


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YouTube Downloader Plus")
        self.resize(780, 520)
        self.worker = None
        self.closing = False
        self.cancelling = False
        self.analyzed_url = None
        self.video_choices = []
        self.audio_choice = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        title = QLabel(self.windowTitle())
        title.setStyleSheet("font-size:24px;font-weight:700")
        layout.addWidget(title)
        layout.addWidget(QLabel("Paste a link to media you have permission to download."))
        link_row = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…")
        self.url.setAccessibleName("Video URL")
        self.url.textChanged.connect(self.invalidate)
        self.url.returnPressed.connect(self.analyze_link)
        self.analyze = QPushButton("Analyze link")
        self.analyze.clicked.connect(self.analyze_link)
        link_row.addWidget(self.url, 1)
        link_row.addWidget(self.analyze)
        layout.addLayout(link_row)
        self.media_title = QLabel("Analyze a link to see the available qualities.")
        self.media_title.setTextFormat(Qt.TextFormat.PlainText)
        self.media_title.setWordWrap(True)
        layout.addWidget(self.media_title)

        row = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItems(["MP4 Video", "MP3 Audio"])
        self.quality = QComboBox()
        self.kind.currentIndexChanged.connect(self.update_mode)
        self.quality.currentIndexChanged.connect(self.update_size)
        self.kind.setAccessibleName("Format")
        self.quality.setAccessibleName("Available quality")
        row.addWidget(QLabel("Format"))
        row.addWidget(self.kind)
        row.addWidget(QLabel("Available quality"))
        row.addWidget(self.quality, 1)
        layout.addLayout(row)
        self.size = QLabel("Transfer size: —")
        layout.addWidget(self.size)

        default = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        self.folder = QLineEdit(str(Path(default or Path.home()) / "YouTube Downloads"))
        self.folder.setAccessibleName("Destination folder")
        self.choose = QPushButton("Choose folder…")
        self.choose.clicked.connect(self.choose_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(self.choose)
        layout.addLayout(folder_row)
        self.fast = QCheckBox("Use up to 8 concurrent fragments where supported")
        self.fast.setChecked(True)
        layout.addWidget(self.fast)

        actions = QHBoxLayout()
        self.start = QPushButton("Start download")
        self.start.clicked.connect(self.start_download)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.cancel_download)
        self.cancel.setEnabled(False)
        actions.addWidget(self.start, 1)
        actions.addWidget(self.cancel)
        layout.addLayout(actions)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.stats = QLabel("Downloaded: —   |   Total: —   |   Remaining: —")
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        self.status = QLabel("Ready")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(200)
        self.log.setAccessibleName("Download log")
        layout.addWidget(self.log, 1)
        self.update_mode()

    def invalidate(self):
        self.analyzed_url = None
        self.video_choices = []
        self.audio_choice = None
        self.media_title.setText("Analyze a link to see the available qualities.")
        self.update_mode()

    def update_mode(self):
        self.quality.clear()
        choices = [self.audio_choice] if self.kind.currentIndex() == 1 else self.video_choices
        for i, choice in enumerate(c for c in choices if c):
            prefix = "Best available · " if i == 0 and not choice.audio else ""
            self.quality.addItem(prefix + choice.label, choice)
        self.kind.setEnabled(self.worker is None and self.analyzed_url is not None)
        self.quality.setEnabled(self.worker is None and self.quality.count() > 0)
        self.start.setEnabled(self.worker is None and self.quality.count() > 0)
        self.update_size()

    def update_size(self):
        choice = self.quality.currentData()
        self.size.setText("Transfer size: " + (byte_label(choice.size, choice.estimated) if choice else "—")
                          + (" · final MP3 size may differ" if choice and choice.audio else ""))

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def set_busy(self, busy):
        for control in (self.analyze, self.url, self.folder, self.choose, self.fast):
            control.setEnabled(not busy)
        self.cancel.setEnabled(busy)
        self.kind.setEnabled(not busy and self.analyzed_url is not None)
        self.quality.setEnabled(not busy and self.quality.count() > 0)
        self.start.setEnabled(not busy and self.quality.count() > 0)

    def analyze_link(self):
        if self.worker is not None:
            return
        self.invalidate()
        self.log.clear()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.stats.setText("Downloaded: —   |   Total: —   |   Remaining: —")
        url = self.url.text().strip()
        try:
            validate_url(url)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.worker = AnalyzeWorker(url)
        self.worker.finished.connect(self.on_analysis_finished)
        self.set_busy(True)
        self.status.setText("Analyzing link…")
        self.progress.setRange(0, 0)
        self.worker.start()

    def on_analysis_finished(self):
        worker = self.worker
        ok, result = worker.result
        cancelled = self.cancelling
        self.worker = None
        self.cancelling = False
        worker.deleteLater()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        if ok and not cancelled:
            title, self.video_choices, self.audio_choice = result
            self.analyzed_url = worker.url
            self.media_title.setText(title)
            self.kind.setCurrentIndex(0 if self.video_choices else 1)
            self.status.setText("Select a source quality and start downloading.")
        else:
            self.status.setText("Analysis cancelled." if cancelled else result)
        self.set_busy(False)
        self.update_mode()
        if self.closing:
            self.close()

    def start_download(self):
        if self.worker is not None:
            return
        choice = self.quality.currentData()
        url = self.url.text().strip()
        folder = self.folder.text().strip()
        if not choice or self.analyzed_url != url:
            self.status.setText("Analyze the link first.")
            return
        if not folder:
            self.status.setText("Choose a download folder.")
            return
        self.log.clear()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.worker = DownloadWorker(url, folder, choice, self.fast.isChecked())
        self.worker.progress.connect(self.on_progress)
        self.worker.message.connect(self.log.appendPlainText)
        self.worker.finished.connect(self.on_finished)
        self.set_busy(True)
        self.stats.setText(f"Downloaded: 0.00 MB   |   Total: {byte_label(choice.size, choice.estimated)}"
                           f"   |   Remaining: {byte_label(choice.size, choice.estimated)}")
        self.status.setText("Starting…")
        self.worker.start()

    def on_progress(self, pct, status, stats):
        if self.cancelling or self.worker is None:
            return
        self.progress.setRange(0, 0 if pct < 0 else 100)
        if pct >= 0:
            self.progress.setValue(pct)
        self.status.setText(status)
        self.stats.setText(stats)

    def cancel_download(self):
        if self.worker is not None:
            self.cancelling = True
            self.worker.requestInterruption()
            self.cancel.setEnabled(False)
            self.status.setText("Stopping after the current network or processing step…")

    def closeEvent(self, event):
        if self.worker is None:
            event.accept()
            return
        self.closing = True
        self.cancel_download()
        event.ignore()

    def on_finished(self):
        ok, message = self.worker.result
        size = self.worker.output_size
        self.worker.deleteLater()
        self.worker = None
        self.cancelling = False
        self.set_busy(False)
        self.progress.setRange(0, 100)
        if ok:
            self.progress.setValue(100)
            self.stats.setText(f"Complete · Final file: {byte_label(size)} · Remaining: 0.00 MB")
        self.log.appendPlainText(message)
        self.status.setText("File ready." if ok else "Stopped. See the log for details.")
        if self.closing:
            self.close()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Window()
    if "--smoke-test" in sys.argv:
        return 0 if window.analyze.isEnabled() and not window.start.isEnabled() else 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
