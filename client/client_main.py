# client/client_main.py

import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from client.network_client import NetworkClient
from client.preferences import load_preferences, load_theme_stylesheet
from client.ui.main_window import MainWindow
from client.ui.splash_screen import SplashScreen


def load_stylesheet(theme_name=None):
    chosen = theme_name or load_preferences().get("theme", "light")
    return load_theme_stylesheet(chosen)


def run_client_app():
    app = QApplication(sys.argv)
    app.setApplicationName("VibeChat")

    logo_path = os.path.join(
        os.path.dirname(__file__),
        "ui",
        "assets",
        "logo.png",
    )
    if os.path.exists(logo_path):
        app.setWindowIcon(QIcon(logo_path))

    app.setStyleSheet(load_stylesheet())

    network_client = NetworkClient()
    main_window = MainWindow(network_client)

    def show_main():
        main_window.show()

    splash = SplashScreen(on_finish_callback=show_main)
    splash.show()

    sys.exit(app.exec())
