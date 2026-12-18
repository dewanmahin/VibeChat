# client/ui/splash_screen.py

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QVBoxLayout, QWidget


class SplashScreen(QWidget):
    def __init__(self, on_finish_callback=None, duration_ms=1400):
        super().__init__()
        self.on_finish_callback = on_finish_callback
        self._finished = False
        self._progress = 0

        self.setWindowTitle("VibeChat")
        self.setFixedSize(640, 420)
        self.setWindowFlag(Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)

        self.build_ui()

        self._step_timer = QTimer(self)
        self._step_timer.setInterval(max(15, duration_ms // 50))
        self._step_timer.timeout.connect(self._advance_progress)
        self._step_timer.start()

    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)

        card = QFrame()
        card.setObjectName("splashCard")

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(44, 36, 44, 36)
        card_layout.setSpacing(12)

        logo = QLabel()
        logo.setAlignment(Qt.AlignCenter)

        logo_path = os.path.join(os.path.dirname(__file__), "assets", "logo.png")
        if os.path.exists(logo_path):
            pixmap = QPixmap(logo_path).scaled(
                120, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            logo.setPixmap(pixmap)

        title = QLabel("VibeChat")
        title.setObjectName("splashTitle")
        title.setAlignment(Qt.AlignCenter)

        subtitle = QLabel("Real-time messaging, rooms, and private chats")
        subtitle.setObjectName("splashSubtitle")
        subtitle.setAlignment(Qt.AlignCenter)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("splashProgress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setFixedWidth(260)

        footer = QLabel("Initializing workspace...")
        footer.setObjectName("splashFooter")
        footer.setAlignment(Qt.AlignCenter)

        card_layout.addStretch()
        card_layout.addWidget(logo)
        card_layout.addWidget(title)
        card_layout.addWidget(subtitle)
        card_layout.addSpacing(14)
        card_layout.addWidget(self.progress_bar, alignment=Qt.AlignCenter)
        card_layout.addSpacing(4)
        card_layout.addWidget(footer)
        card_layout.addStretch()

        root.addWidget(card)

    def _advance_progress(self):
        self._progress += 2
        self.progress_bar.setValue(min(100, self._progress))
        if self._progress >= 100:
            self.finish_splash()

    def finish_splash(self):
        if self._finished:
            return
        self._finished = True
        self._step_timer.stop()
        self.close()
        if self.on_finish_callback:
            self.on_finish_callback()

    def closeEvent(self, event):
        self._step_timer.stop()
        super().closeEvent(event)
