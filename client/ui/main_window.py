# client/ui/main_window.py

from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from client.ui.login_window import LoginWindow


class MainWindow(QWidget):
    """
    Single persistent top-level OS window hosting Login and Chat views in a
    QStackedWidget so the window NEVER resizes, moves, or flashes across
    login and logout transitions.
    """

    def __init__(self, network_client):
        super().__init__()
        self.network_client = network_client
        self.setObjectName("mainWindow")
        self.setWindowTitle("VibeChat - Sign In")
        self.resize(1200, 760)
        self.setMinimumSize(960, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack)

        self.login_window = LoginWindow(network_client, host_window=self)
        self.stack.addWidget(self.login_window)
        self.stack.setCurrentWidget(self.login_window)
        self.chat_window = None

    def show_chat(self, chat_window):
        if self.chat_window is not None:
            self.stack.removeWidget(self.chat_window)
            self.chat_window.deleteLater()
        self.chat_window = chat_window
        self.stack.addWidget(chat_window)
        self.stack.setCurrentWidget(chat_window)
        self.setWindowTitle(chat_window.windowTitle())

    def show_login(self):
        if self.chat_window is not None:
            old_chat = self.chat_window
            self.chat_window = None
            old_chat.cleanup_view()
            self.stack.removeWidget(old_chat)
            old_chat.deleteLater()
        self.stack.setCurrentWidget(self.login_window)
        self.setWindowTitle(self.login_window.windowTitle())

    def closeEvent(self, event):
        if self.chat_window is not None:
            self.chat_window.cleanup_view()
        if self.network_client.connected:
            self.network_client.logout()
        super().closeEvent(event)
