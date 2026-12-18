# client/ui/login_window.py

import os
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from client.controllers.login_controller import LoginController
from client.preferences import apply_theme, load_preferences
from shared.config import HOST, MIN_PASSWORD_LENGTH, MIN_USERNAME_LENGTH, PORT, TLS_ENABLED
from shared.discovery import discover_lan_servers


class LoginWindow(QWidget):
    lan_scan_finished = Signal(list)

    def __init__(self, network_client, host_window=None):
        super().__init__()
        self.network_client = network_client
        self.host_window = host_window
        self.controller = LoginController(self, network_client, host_window=host_window)
        self.auth_mode = "login"
        self._pw_visible = False
        self.current_theme = load_preferences().get("theme", "light")

        self.lan_scan_finished.connect(self._on_lan_scan_finished)

        self.setWindowTitle("VibeChat - Sign In")
        if host_window is None:
            self.resize(1200, 760)
            self.setMinimumSize(960, 620)
        self.build_ui()

    def build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 28)
        root.setSpacing(24)

        # --- LEFT HERO PANEL ---
        hero = QFrame()
        hero.setObjectName("authHeroPanel")
        hero.setMinimumWidth(360)
        hero.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(42, 38, 42, 36)
        hero_layout.setSpacing(18)

        # Brand header
        brand_row = QHBoxLayout()
        brand_row.setSpacing(14)

        logo_box = QFrame()
        logo_box.setObjectName("heroLogoBox")
        logo_box.setFixedSize(58, 58)
        logo_box_layout = QVBoxLayout(logo_box)
        logo_box_layout.setContentsMargins(6, 6, 6, 6)

        logo_label = QLabel()
        logo_label.setAlignment(Qt.AlignCenter)
        logo_path = os.path.join(os.path.dirname(__file__), "assets", "logo.png")
        if os.path.exists(logo_path):
            pixmap = QPixmap(logo_path).scaled(
                44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            logo_label.setPixmap(pixmap)
        logo_box_layout.addWidget(logo_label)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(2)
        brand_name = QLabel("VibeChat")
        brand_name.setObjectName("brandTitle")
        brand_tag = QLabel("REAL-TIME TCP · E2EE MESSENGER")
        brand_tag.setObjectName("authBadge")
        brand_col.addWidget(brand_name)
        brand_col.addWidget(brand_tag)

        brand_row.addWidget(logo_box)
        brand_row.addLayout(brand_col)
        brand_row.addStretch()

        headline = QLabel("Where fast teams\nconnect securely.")
        headline.setObjectName("authHeadline")
        headline.setWordWrap(True)
        headline.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        subtitle = QLabel(
            "Built for low-latency socket communication with End-to-End "
            "Encrypted direct messages, custom rooms, and real-time packet telemetry."
        )
        subtitle.setObjectName("authSubtitle")
        subtitle.setWordWrap(True)
        subtitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        # Feature highlight cards
        features_col = QVBoxLayout()
        features_col.setSpacing(12)
        feature_items = [
            (
                "E2EE",
                "End-to-End Encrypted DMs",
                "2048-bit Diffie-Hellman + HMAC-SHA256 encryption, including offline messages.",
            ),
            (
                "LAN",
                "UDP Auto-Discovery & File Sharing",
                "Find local servers in one click and share files or images up to 5 MB.",
            ),
            (
                "LIVE",
                "Receipts, Reactions & Packet Sniffer",
                "Real-time read receipts, quote-replies, typing status, and TX/RX packet logs.",
            ),
        ]
        for code, f_title, f_desc in feature_items:
            f_card = QFrame()
            f_card.setObjectName("featureRowCard")
            f_row = QHBoxLayout(f_card)
            f_row.setContentsMargins(16, 14, 16, 14)
            f_row.setSpacing(14)

            icon = QLabel(code)
            icon.setObjectName("featureIconBadge")
            icon.setAlignment(Qt.AlignCenter)
            icon.setFixedSize(46, 36)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(2)
            t_lbl = QLabel(f_title)
            t_lbl.setObjectName("featureTitle")
            t_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            d_lbl = QLabel(f_desc)
            d_lbl.setObjectName("featureDesc")
            d_lbl.setWordWrap(True)
            d_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(d_lbl)

            f_row.addWidget(icon, alignment=Qt.AlignTop)
            f_row.addLayout(txt_col, stretch=1)
            features_col.addWidget(f_card)

        hero_footer = QLabel("TCP / TLS Sockets  ·  UDP Discovery (5001)  ·  Scrypt Auth")
        hero_footer.setObjectName("heroFooter")
        hero_footer.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        hero_layout.addLayout(brand_row)
        hero_layout.addSpacing(8)
        hero_layout.addWidget(headline)
        hero_layout.addWidget(subtitle)
        hero_layout.addSpacing(8)
        hero_layout.addLayout(features_col)
        hero_layout.addStretch()
        hero_layout.addWidget(hero_footer)

        # --- RIGHT AUTH CARD ---
        auth_card = QFrame()
        auth_card.setObjectName("authCard")
        auth_card.setFixedWidth(460)
        card_outer = QVBoxLayout(auth_card)
        card_outer.setContentsMargins(38, 34, 38, 34)
        card_outer.setSpacing(14)

        # Header + Theme Switcher
        top_row = QHBoxLayout()
        self.title_label = QLabel("Welcome back")
        self.title_label.setObjectName("authTitle")
        self.theme_btn = QPushButton("Dark" if self.current_theme == "light" else "Light")
        self.theme_btn.setObjectName("smallActionButton")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.clicked.connect(self.toggle_theme)
        top_row.addWidget(self.title_label)
        top_row.addStretch()
        top_row.addWidget(self.theme_btn)

        self.subtitle_label = QLabel("Sign in to your VibeChat workspace.")
        self.subtitle_label.setObjectName("authFormSubtitle")

        # Mode toggle bar
        mode_bar = QFrame()
        mode_bar.setObjectName("modeToggleBar")
        mode_layout = QHBoxLayout(mode_bar)
        mode_layout.setContentsMargins(4, 4, 4, 4)
        mode_layout.setSpacing(4)

        self.sign_in_tab = QPushButton("Sign In")
        self.sign_in_tab.setObjectName("modeTab")
        self.sign_in_tab.setProperty("active", True)
        self.sign_in_tab.setCursor(Qt.PointingHandCursor)
        self.sign_in_tab.clicked.connect(lambda: self.set_auth_mode("login"))

        self.register_tab = QPushButton("Create Account")
        self.register_tab.setObjectName("modeTab")
        self.register_tab.setProperty("active", False)
        self.register_tab.setCursor(Qt.PointingHandCursor)
        self.register_tab.clicked.connect(lambda: self.set_auth_mode("register"))

        mode_layout.addWidget(self.sign_in_tab)
        mode_layout.addWidget(self.register_tab)

        # Labeled inputs
        user_lbl = QLabel("Username")
        user_lbl.setObjectName("fieldLabel")
        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("Enter your username")
        self.username_input.setFixedHeight(44)
        self.username_input.returnPressed.connect(self.on_submit_clicked)

        pw_lbl = QLabel("Password")
        pw_lbl.setObjectName("fieldLabel")

        pw_row = QHBoxLayout()
        pw_row.setSpacing(8)
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Enter your password")
        self.password_input.setEchoMode(QLineEdit.Password)
        self.password_input.setFixedHeight(44)
        self.password_input.returnPressed.connect(self.on_submit_clicked)

        self.show_pw_btn = QPushButton("Show")
        self.show_pw_btn.setObjectName("smallActionButton")
        self.show_pw_btn.setFixedHeight(44)
        self.show_pw_btn.setFixedWidth(64)
        self.show_pw_btn.setCursor(Qt.PointingHandCursor)
        self.show_pw_btn.clicked.connect(self._toggle_password_visibility)
        pw_row.addWidget(self.password_input, stretch=1)
        pw_row.addWidget(self.show_pw_btn)

        self.confirm_lbl = QLabel("Confirm Password")
        self.confirm_lbl.setObjectName("fieldLabel")
        self.confirm_lbl.hide()

        self.confirm_password_input = QLineEdit()
        self.confirm_password_input.setPlaceholderText("Re-enter your password")
        self.confirm_password_input.setEchoMode(QLineEdit.Password)
        self.confirm_password_input.setFixedHeight(44)
        self.confirm_password_input.returnPressed.connect(self.on_submit_clicked)
        self.confirm_password_input.hide()

        self.error_label = QLabel("")
        self.error_label.setObjectName("authError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()

        self.login_button = QPushButton("Sign In")
        self.login_button.setObjectName("primaryButton")
        self.login_button.setFixedHeight(46)
        self.login_button.setCursor(Qt.PointingHandCursor)
        self.login_button.clicked.connect(self.on_submit_clicked)

        # Framed Server Connection Card at bottom of Auth Card
        server_card = QFrame()
        server_card.setObjectName("serverCard")
        sc_layout = QVBoxLayout(server_card)
        sc_layout.setContentsMargins(14, 12, 14, 12)
        sc_layout.setSpacing(8)

        server_hdr = QHBoxLayout()
        self.server_toggle_btn = QPushButton(f"Server: {HOST}:{PORT}  (Configure)")
        self.server_toggle_btn.setObjectName("linkButton")
        self.server_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.server_toggle_btn.clicked.connect(self._toggle_server_settings)

        self.scan_lan_btn = QPushButton("Scan LAN")
        self.scan_lan_btn.setObjectName("smallActionButton")
        self.scan_lan_btn.setCursor(Qt.PointingHandCursor)
        self.scan_lan_btn.setToolTip("Broadcast UDP discovery probe to find VibeChat servers on LAN")
        self.scan_lan_btn.clicked.connect(self.scan_lan_servers)

        server_hdr.addWidget(self.server_toggle_btn)
        server_hdr.addStretch()
        server_hdr.addWidget(self.scan_lan_btn)

        self.server_panel = QWidget()
        server_panel_layout = QVBoxLayout(self.server_panel)
        server_panel_layout.setContentsMargins(0, 4, 0, 0)
        server_panel_layout.setSpacing(8)

        server_row = QHBoxLayout()
        server_row.setContentsMargins(0, 0, 0, 0)
        server_row.setSpacing(8)

        self.host_input = QLineEdit(HOST)
        self.host_input.setPlaceholderText("Server Host")
        self.host_input.textChanged.connect(self._update_server_toggle_label)

        self.port_input = QLineEdit(str(PORT))
        self.port_input.setPlaceholderText("Port")
        self.port_input.setFixedWidth(92)
        self.port_input.textChanged.connect(self._update_server_toggle_label)

        server_row.addWidget(self.host_input)
        server_row.addWidget(self.port_input)

        self.tls_checkbox = QCheckBox("Use TLS Encryption (requires TLS server)")
        self.tls_checkbox.setChecked(TLS_ENABLED)

        server_panel_layout.addLayout(server_row)
        server_panel_layout.addWidget(self.tls_checkbox)
        self.server_panel.hide()

        self.scan_status_label = QLabel("")
        self.scan_status_label.setObjectName("hintLabel")
        self.scan_status_label.setWordWrap(True)
        self.scan_status_label.hide()

        sc_layout.addLayout(server_hdr)
        sc_layout.addWidget(self.server_panel)
        sc_layout.addWidget(self.scan_status_label)

        # Assemble balanced Auth Card
        card_outer.addLayout(top_row)
        card_outer.addWidget(self.subtitle_label)
        card_outer.addSpacing(4)
        card_outer.addWidget(mode_bar)
        card_outer.addSpacing(6)
        card_outer.addWidget(user_lbl)
        card_outer.addWidget(self.username_input)
        card_outer.addWidget(pw_lbl)
        card_outer.addLayout(pw_row)
        card_outer.addWidget(self.confirm_lbl)
        card_outer.addWidget(self.confirm_password_input)
        card_outer.addWidget(self.error_label)
        card_outer.addSpacing(4)
        card_outer.addWidget(self.login_button)
        card_outer.addStretch()
        card_outer.addWidget(server_card)

        root.addWidget(hero, stretch=1)
        root.addWidget(auth_card)

    def _toggle_password_visibility(self):
        self._pw_visible = not self._pw_visible
        mode = QLineEdit.Normal if self._pw_visible else QLineEdit.Password
        self.password_input.setEchoMode(mode)
        self.confirm_password_input.setEchoMode(mode)
        self.show_pw_btn.setText("Hide" if self._pw_visible else "Show")

    def toggle_theme(self):
        self.current_theme = "dark" if self.current_theme == "light" else "light"
        apply_theme(QApplication.instance(), self.current_theme)
        self.theme_btn.setText("Dark" if self.current_theme == "light" else "Light")

    def scan_lan_servers(self):
        self.scan_lan_btn.setEnabled(False)
        self.scan_lan_btn.setText("Scanning...")
        self.scan_status_label.setText("Broadcasting UDP discovery probe on LAN...")
        self.scan_status_label.show()

        def worker():
            results = discover_lan_servers(timeout=1.0)
            self.lan_scan_finished.emit(results)

        threading.Thread(target=worker, daemon=True).start()

    def _on_lan_scan_finished(self, servers):
        self.scan_lan_btn.setEnabled(True)
        self.scan_lan_btn.setText("Scan LAN")

        if not servers:
            self.scan_status_label.setText("No VibeChat servers found via UDP broadcast.")
            self.scan_status_label.show()
            return

        chosen = servers[0]
        if len(servers) > 1:
            options = [
                f"{s['name']} — {s['host']}:{s['port']} ({s['rtt_ms']} ms)"
                for s in servers
            ]
            label, ok = QInputDialog.getItem(
                self,
                "Discovered LAN Servers",
                "Select a VibeChat server:",
                options,
                0,
                False,
            )
            if not ok:
                return
            chosen = servers[options.index(label)]

        self.host_input.setText(str(chosen["host"]))
        self.port_input.setText(str(chosen["port"]))
        self.tls_checkbox.setChecked(bool(chosen.get("tls", False)))
        self.scan_status_label.setText(
            f"Found {chosen['name']} at {chosen['host']}:{chosen['port']} ({chosen['rtt_ms']} ms)"
        )
        self.scan_status_label.show()

    def _toggle_server_settings(self):
        visible = not self.server_panel.isVisible()
        self.server_panel.setVisible(visible)
        self._update_server_toggle_label()

    def _update_server_toggle_label(self):
        state = "Hide" if self.server_panel.isVisible() else "Configure"
        host = self.host_input.text().strip() or HOST
        port = self.port_input.text().strip() or str(PORT)
        self.server_toggle_btn.setText(f"Server: {host}:{port}  ({state})")

    def set_auth_mode(self, mode):
        self.auth_mode = mode
        is_register = mode == "register"

        self.sign_in_tab.setProperty("active", not is_register)
        self.register_tab.setProperty("active", is_register)
        self.sign_in_tab.style().unpolish(self.sign_in_tab)
        self.sign_in_tab.style().polish(self.sign_in_tab)
        self.register_tab.style().unpolish(self.register_tab)
        self.register_tab.style().polish(self.register_tab)

        self.confirm_lbl.setVisible(is_register)
        self.confirm_password_input.setVisible(is_register)
        self.error_label.hide()

        if is_register:
            self.setWindowTitle("VibeChat - Create Account")
            self.title_label.setText("Create account")
            self.subtitle_label.setText("Pick a username and password to get started.")
            self.login_button.setText("Create Account")
        else:
            self.setWindowTitle("VibeChat - Sign In")
            self.title_label.setText("Welcome back")
            self.subtitle_label.setText("Sign in to your VibeChat workspace.")
            self.login_button.setText("Sign In")
        if self.host_window is not None:
            self.host_window.setWindowTitle(self.windowTitle())

    def on_submit_clicked(self):
        user = self.username_input.text().strip()
        pw = self.password_input.text()

        if not user or not pw:
            self.show_error("Please enter both username and password.")
            return

        if self.auth_mode == "register":
            if len(user) < MIN_USERNAME_LENGTH:
                self.show_error(
                    f"Username must be at least {MIN_USERNAME_LENGTH} characters."
                )
                return
            if len(pw) < MIN_PASSWORD_LENGTH:
                self.show_error(
                    f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
                )
                return
            if pw != self.confirm_password_input.text():
                self.show_error("Passwords do not match.")
                return

        host = self.host_input.text().strip() or HOST
        port_text = self.port_input.text().strip() or str(PORT)
        try:
            port = int(port_text)
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            self.show_error("Port must be a number between 1 and 65535.")
            return

        self.error_label.hide()
        self.login_button.setEnabled(False)
        self.login_button.setText(
            "Creating account..." if self.auth_mode == "register" else "Signing in..."
        )
        self.controller.authenticate(
            user,
            pw,
            mode=self.auth_mode,
            host=host,
            port=port,
            use_tls=self.tls_checkbox.isChecked(),
        )

    def show_error(self, message):
        self.error_label.setText(message)
        self.error_label.show()
        self.login_button.setEnabled(True)
        self.login_button.setText(
            "Create Account" if self.auth_mode == "register" else "Sign In"
        )

    def reset_form(self, keep_username=False):
        if not keep_username:
            self.username_input.clear()
        self.password_input.clear()
        self.confirm_password_input.clear()
        self.error_label.hide()
        self.login_button.setEnabled(True)
        self.login_button.setText(
            "Create Account" if self.auth_mode == "register" else "Sign In"
        )
        self.current_theme = load_preferences().get("theme", "light")
        self.theme_btn.setText("Dark" if self.current_theme == "light" else "Light")
