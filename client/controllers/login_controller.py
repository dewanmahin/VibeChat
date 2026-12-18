# client/controllers/login_controller.py

from client.ui.chat_window import ChatWindow


class LoginController:
    def __init__(self, login_window, network_client, host_window=None):
        self.login_window = login_window
        self.network_client = network_client
        self.host_window = host_window
        self.chat_window = None
        self._pending_notice = None

        self.network_client.login_success.connect(self.handle_login_success)
        self.network_client.login_failed.connect(self.handle_login_failed)
        self.network_client.kicked_or_banned.connect(self.handle_kicked_or_banned)
        self.network_client.disconnected.connect(self.handle_logout_return)

    def authenticate(
        self,
        username,
        password,
        mode="login",
        host=None,
        port=None,
        use_tls=None,
    ):
        self._pending_notice = None
        self.network_client.connect_to_server(
            username=username,
            password=password,
            mode=mode,
            host=host,
            port=port,
            use_tls=use_tls,
        )

    def login(self, username, password):
        self.authenticate(username, password, mode="login")

    def handle_login_success(self, packet):
        if self.chat_window is not None:
            self.chat_window.cleanup_view()
            self.chat_window = None

        self.chat_window = ChatWindow(
            network_client=self.network_client,
            username=self.network_client.username,
            initial_users=packet.get("users", []),
            initial_offline_users=packet.get("offline_users", []),
            initial_rooms=packet.get("rooms", []),
            is_admin=bool(packet.get("is_admin", False)),
            initial_public_history=packet.get("public_history", []),
            initial_unread_dms=packet.get("unread_dms", {}),
        )

        if self.host_window is not None:
            self.host_window.show_chat(self.chat_window)
        else:
            self.chat_window.setGeometry(self.login_window.geometry())
            self.chat_window.show()
            self.login_window.hide()

        self.login_window.reset_form(keep_username=True)

    def handle_login_failed(self, message):
        self.login_window.show_error(message)

    def handle_kicked_or_banned(self, message):
        self._pending_notice = message

    def handle_logout_return(self):
        self.login_window.reset_form(keep_username=True)
        if self._pending_notice:
            self.login_window.show_error(self._pending_notice)
            self._pending_notice = None

        if self.host_window is not None:
            self.chat_window = None
            self.host_window.show_login()
        else:
            if self.chat_window is not None:
                self.chat_window.cleanup_and_close()
                self.chat_window = None
            self.login_window.show()
            self.login_window.raise_()
            self.login_window.activateWindow()
