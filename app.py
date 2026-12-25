"""Desktop interface for YouTube Downloader Plus."""

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QStandardPaths
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from downloader import QUALITY, DownloadWorker, validate_url


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YouTube Downloader Plus")
        self.resize(680, 470)
        self.worker = None
        self.closing = False
        self.cancelling = False
        layout = QVBoxLayout(self)
        title = QLabel(self.windowTitle())
        title.setStyleSheet("font-size:24px;font-weight:700")
        layout.addWidget(title)
        layout.addWidget(QLabel("Paste a link to a video you have permission to download."))
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…")
        self.url.setAccessibleName("Video URL")
        layout.addWidget(self.url)

        row = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItems(["MP4 Video", "MP3 Audio"])
        self.quality = QComboBox()
        self.quality.addItems(list(QUALITY))
        self.kind.currentIndexChanged.connect(self.update_mode)
        self.kind.setAccessibleName("Format")
        self.quality.setAccessibleName("Maximum quality")
        row.addWidget(QLabel("Format"))
        row.addWidget(self.kind)
        row.addWidget(QLabel("Maximum quality"))
        row.addWidget(self.quality, 1)
        layout.addLayout(row)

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
        self.status = QLabel("Ready")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(200)
        self.log.setAccessibleName("Download log")
        layout.addWidget(self.log, 1)

    def update_mode(self):
        self.quality.setEnabled(self.worker is None and self.kind.currentIndex() == 0)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def set_busy(self, busy):
        for control in (self.start, self.url, self.kind, self.folder, self.choose, self.fast):
            control.setEnabled(not busy)
        self.cancel.setEnabled(busy)
        self.update_mode()

    def start_download(self):
        if self.worker is not None:
            return
        self.log.clear()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        url = self.url.text().strip()
        folder = self.folder.text().strip()
        try:
            validate_url(url)
            if not folder:
                raise ValueError("Choose a download folder.")
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.worker = DownloadWorker(url, folder, self.kind.currentIndex() == 1,
                                     self.quality.currentText(), self.fast.isChecked())
        self.worker.progress.connect(self.on_progress)
        self.worker.message.connect(self.log.appendPlainText)
        # Use QThread's native finished signal, after run() has returned.
        self.worker.finished.connect(self.on_finished)
        self.set_busy(True)
        self.on_progress(-1, "Starting…")
        self.worker.start()

    def on_progress(self, pct, status):
        if self.cancelling or self.worker is None:
            return
        self.progress.setRange(0, 0 if pct < 0 else 100)
        if pct >= 0:
            self.progress.setValue(pct)
        self.status.setText(status)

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
        self.worker.deleteLater()
        self.worker = None
        self.cancelling = False
        self.set_busy(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if ok else 0)
        self.log.appendPlainText(message)
        self.status.setText("File ready." if ok else "Stopped. See the log for details.")
        if self.closing:
            self.close()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Window()
    if "--smoke-test" in sys.argv:
        return 0 if window.start.isEnabled() else 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
