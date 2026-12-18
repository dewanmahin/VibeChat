# client/ui/chat_window.py

import time
from datetime import datetime

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from client.controllers.chat_controller import ChatController
from client.preferences import apply_theme, load_preferences
from client.ui.widgets.message_bubble import MessageBubble
from client.ui.widgets.network_inspector import NetworkInspectorDialog
from client.ui.widgets.room_list_item import RoomListItem
from client.ui.widgets.user_list_item import UserListItem
from shared.config import DEFAULT_ROOM

QUICK_EMOJIS = [
    "😀", "😂", "😍", "🥳", "🤔", "😎",
    "😭", "😡", "🤩", "🙏", "👍", "👎",
    "👏", "🙌", "🔥", "🚀", "💯", "✨",
    "❤️", "💙", "🎉", "👋", "✅", "⚡",
]


class ChatWindow(QWidget):
    def __init__(
        self,
        network_client,
        username,
        initial_users=None,
        initial_offline_users=None,
        initial_rooms=None,
        is_admin=False,
        initial_public_history=None,
        initial_unread_dms=None,
    ):
        super().__init__()
        self.network_client = network_client
        self.username = username
        self.is_admin = is_admin
        self.current_theme = load_preferences().get("theme", "light")
        self._closing_programmatically = False
        self._signals_connected = False

        self.target_mode = "public"
        self.target_name = None

        self.online_users = list(initial_users or [])
        self.offline_users = list(initial_offline_users or [])
        self.all_rooms = list(initial_rooms or [DEFAULT_ROOM])
        self.joined_rooms = {DEFAULT_ROOM}

        self.conversations = {
            ("public", None): [],
            ("room", DEFAULT_ROOM): [],
        }
        self.unread_counts = {}
        for sender_name, count in (initial_unread_dms or {}).items():
            if count > 0 and sender_name != self.username:
                self.unread_counts[("private", sender_name)] = int(count)

        self.loaded_histories = {("public", None)}
        self.typing_users = {}
        self._pending_reply = None
        self._is_currently_typing = False
        self._last_typing_sent = 0.0
        self._search_query = ""
        self._inspector_dialog = None

        self.controller = ChatController(self, network_client)

        self.setWindowTitle(f"VibeChat - {username}")
        self.resize(1200, 760)
        self.setMinimumSize(820, 560)

        self.build_ui()
        self.connect_signals()

        self.message_input.installEventFilter(self)

        search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        search_shortcut.activated.connect(self._focus_search)

        self._typing_idle_timer = QTimer(self)
        self._typing_idle_timer.setSingleShot(True)
        self._typing_idle_timer.setInterval(2500)
        self._typing_idle_timer.timeout.connect(self._stop_typing)

        self._ping_timer = QTimer(self)
        self._ping_timer.setInterval(5000)
        self._ping_timer.timeout.connect(self._send_heartbeat)
        self._ping_timer.start()

        self.update_user_list(self.online_users)
        self.update_room_list(self.all_rooms)

        if initial_public_history:
            self._ingest_history_rows(("public", None), initial_public_history)
            self.conversations[("public", None)].append(
                {"kind": "notice", "text": "Loaded recent public history"}
            )
        else:
            self.conversations[("public", None)].append(
                {
                    "kind": "notice",
                    "text": f"Welcome to VibeChat, {self.username}! Right-click any message to reply or react.",
                }
            )

        self.activate_public_mode(announce=False)
        QTimer.singleShot(250, self._send_heartbeat)

    def build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(16)

        # --- SIDEBAR ---
        sidebar = QFrame()
        sidebar.setObjectName("sidebarPanel")
        sidebar.setFixedWidth(296)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(16, 16, 16, 16)
        side_layout.setSpacing(11)

        brand_card = QFrame()
        brand_card.setObjectName("brandCard")
        brand_layout = QVBoxLayout(brand_card)
        brand_layout.setContentsMargins(14, 12, 14, 12)
        brand_layout.setSpacing(4)

        brand_top = QHBoxLayout()
        brand_label = QLabel("VibeChat")
        brand_label.setObjectName("brandTitle")
        brand_top.addWidget(brand_label)
        brand_top.addStretch()

        if self.is_admin:
            admin_badge = QLabel("ADMIN")
            admin_badge.setObjectName("adminBadge")
            brand_top.addWidget(admin_badge)

        user_info = QLabel(f"Signed in as {self.username}")
        user_info.setObjectName("brandSubtitle")

        brand_layout.addLayout(brand_top)
        brand_layout.addWidget(user_info)

        self.public_btn = QPushButton("  Public Chat")
        self.public_btn.setObjectName("publicBtn")
        self.public_btn.setProperty("active", True)
        self.public_btn.setCursor(Qt.PointingHandCursor)
        self.public_btn.clicked.connect(lambda: self.activate_public_mode(announce=False))

        rooms_header = QHBoxLayout()
        rooms_label = QLabel("ROOMS")
        rooms_label.setObjectName("sectionTitle")
        self.new_room_btn = QPushButton("+ Join / New")
        self.new_room_btn.setObjectName("smallActionButton")
        self.new_room_btn.setCursor(Qt.PointingHandCursor)
        self.new_room_btn.clicked.connect(self.prompt_join_room)
        rooms_header.addWidget(rooms_label)
        rooms_header.addStretch()
        rooms_header.addWidget(self.new_room_btn)

        self.room_list = QListWidget()
        self.room_list.setObjectName("roomList")
        self.room_list.setMaximumHeight(155)
        self.room_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.room_list.itemClicked.connect(self.select_room)
        self.room_list.customContextMenuRequested.connect(self._show_room_context_menu)

        self.user_section_label = QLabel("USERS (0 ONLINE)")
        self.user_section_label.setObjectName("sectionTitle")

        self.user_list = QListWidget()
        self.user_list.setObjectName("userList")
        self.user_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.user_list.itemClicked.connect(self.select_private_user)
        self.user_list.customContextMenuRequested.connect(self._show_user_context_menu)

        self.logout_btn = QPushButton("Sign Out")
        self.logout_btn.setObjectName("secondaryButton")
        self.logout_btn.setCursor(Qt.PointingHandCursor)
        self.logout_btn.clicked.connect(self.handle_logout)

        side_layout.addWidget(brand_card)
        side_layout.addWidget(self.public_btn)
        side_layout.addLayout(rooms_header)
        side_layout.addWidget(self.room_list)
        side_layout.addWidget(self.user_section_label)
        side_layout.addWidget(self.user_list, stretch=1)
        side_layout.addWidget(self.logout_btn)

        # --- MAIN CHAT PANEL ---
        main_panel = QFrame()
        main_panel.setObjectName("chatMainPanel")
        main_layout = QVBoxLayout(main_panel)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(10)

        topbar = QFrame()
        topbar.setObjectName("chatTopbar")
        topbar_layout = QHBoxLayout(topbar)
        topbar_layout.setContentsMargins(16, 10, 16, 10)
        topbar_layout.setSpacing(8)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.chat_title = QLabel("Public Chat")
        self.chat_title.setObjectName("chatTitle")
        self.chat_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.e2ee_badge = QLabel("E2EE")
        self.e2ee_badge.setObjectName("e2eeBadge")
        self.e2ee_badge.hide()
        title_row.addWidget(self.chat_title, stretch=1)
        title_row.addWidget(self.e2ee_badge)

        self.chat_subtitle = QLabel("Everyone online can see messages here")
        self.chat_subtitle.setObjectName("chatSubtitle")
        self.chat_subtitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        title_col.addLayout(title_row)
        title_col.addWidget(self.chat_subtitle)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("searchInput")
        self.search_input.setPlaceholderText("Search... (Ctrl+F)")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setFixedWidth(155)
        self.search_input.textChanged.connect(self._on_search_changed)

        self.theme_btn = QPushButton("Dark" if self.current_theme == "light" else "Light")
        self.theme_btn.setObjectName("smallActionButton")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.setToolTip("Toggle Light / Dark theme (/theme)")
        self.theme_btn.clicked.connect(self.toggle_theme)

        self.packets_btn = QPushButton("Packets")
        self.packets_btn.setObjectName("smallActionButton")
        self.packets_btn.setCursor(Qt.PointingHandCursor)
        self.packets_btn.setToolTip("Open Live TX/RX Packet Log (/packets)")
        self.packets_btn.clicked.connect(lambda: self.show_network_inspector(tab_index=1))

        status_text = "● TLS" if self.network_client.tls_enabled else "● Connected"
        self.status_chip = QPushButton(status_text)
        self.status_chip.setObjectName("statusChipBtn")
        self.status_chip.setCursor(Qt.PointingHandCursor)
        self.status_chip.setToolTip("Click to open Live Network Inspector (/stats)")
        self.status_chip.clicked.connect(lambda: self.show_network_inspector(tab_index=0))

        topbar_layout.addLayout(title_col, stretch=1)
        topbar_layout.addWidget(self.search_input)
        topbar_layout.addWidget(self.theme_btn)
        topbar_layout.addWidget(self.packets_btn)
        topbar_layout.addWidget(self.status_chip)

        # Messages scroll area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setObjectName("chatScrollArea")

        self.messages_container = QWidget()
        self.messages_container.setObjectName("messagesContainer")
        self.messages_container.setMinimumWidth(0)
        self.messages_layout = QVBoxLayout(self.messages_container)
        self.messages_layout.setContentsMargins(6, 6, 6, 6)
        self.messages_layout.setSpacing(4)
        self.messages_layout.addStretch()
        self.scroll_area.setWidget(self.messages_container)

        self.typing_label = QLabel("")
        self.typing_label.setObjectName("typingLabel")
        self.typing_label.hide()

        # Reply preview banner (hidden until replying)
        self.reply_banner = QFrame()
        self.reply_banner.setObjectName("replyBanner")
        rb_layout = QHBoxLayout(self.reply_banner)
        rb_layout.setContentsMargins(12, 6, 10, 6)
        self.reply_banner_label = QLabel("")
        self.reply_banner_label.setObjectName("replyQuoteText")
        cancel_reply_btn = QPushButton("Cancel")
        cancel_reply_btn.setObjectName("smallActionButton")
        cancel_reply_btn.setCursor(Qt.PointingHandCursor)
        cancel_reply_btn.clicked.connect(self.clear_reply)
        rb_layout.addWidget(self.reply_banner_label, stretch=1)
        rb_layout.addWidget(cancel_reply_btn)
        self.reply_banner.hide()

        # Composer card
        composer = QFrame()
        composer.setObjectName("composerCard")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(16, 12, 16, 12)
        composer_layout.setSpacing(8)

        context_row = QHBoxLayout()
        self.context_label = QLabel("Messaging Public Chat")
        self.context_label.setObjectName("contextLabel")
        self.context_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hint_label = QLabel("Right-click to reply/react · Enter to send")
        hint_label.setObjectName("hintLabel")
        hint_label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        context_row.addWidget(self.context_label, stretch=1)
        context_row.addWidget(hint_label)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        self.attach_btn = QPushButton("Attach")
        self.attach_btn.setObjectName("iconButton")
        self.attach_btn.setFixedHeight(44)
        self.attach_btn.setCursor(Qt.PointingHandCursor)
        self.attach_btn.setToolTip("Share a file or image (max 5 MB)")
        self.attach_btn.clicked.connect(self.attach_file)

        self.emoji_btn = QPushButton("Emoji")
        self.emoji_btn.setObjectName("iconButton")
        self.emoji_btn.setFixedHeight(44)
        self.emoji_btn.setCursor(Qt.PointingHandCursor)
        self.emoji_btn.setToolTip("Insert emoji")
        self.emoji_btn.clicked.connect(self._show_emoji_picker)

        self.message_input = QTextEdit()
        self.message_input.setPlaceholderText("Write a message or type /help...")
        self.message_input.setFixedHeight(64)
        self.message_input.textChanged.connect(self._on_composer_text_changed)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("primaryButton")
        self.send_btn.setFixedWidth(94)
        self.send_btn.setFixedHeight(44)
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.clicked.connect(self.send_message)

        input_row.addWidget(self.attach_btn, alignment=Qt.AlignBottom)
        input_row.addWidget(self.emoji_btn, alignment=Qt.AlignBottom)
        input_row.addWidget(self.message_input, stretch=1)
        input_row.addWidget(self.send_btn, alignment=Qt.AlignBottom)

        composer_layout.addLayout(context_row)
        composer_layout.addWidget(self.reply_banner)
        composer_layout.addLayout(input_row)

        main_layout.addWidget(topbar)
        main_layout.addWidget(self.scroll_area, stretch=1)
        main_layout.addWidget(self.typing_label)
        main_layout.addWidget(composer)

        root.addWidget(sidebar)
        root.addWidget(main_panel, stretch=1)

    def connect_signals(self):
        if self._signals_connected:
            return
        self.network_client.public_message_received.connect(self.on_public_message)
        self.network_client.private_message_received.connect(self.on_private_message)
        self.network_client.room_message_received.connect(self.on_room_message)
        self.network_client.file_message_received.connect(self.on_file_message)
        self.network_client.typing_received.connect(self.on_typing_received)
        self.network_client.history_received.connect(self.on_history_received)
        self.network_client.receipt_updated.connect(self.on_receipt_updated)
        self.network_client.reaction_updated.connect(self.on_reaction_updated)
        self.network_client.room_joined.connect(self.on_room_joined)
        self.network_client.room_left.connect(self.on_room_left)
        self.network_client.room_notice_received.connect(self.on_room_notice)
        self.network_client.room_list_received.connect(self.update_room_list)
        self.network_client.join_notice_received.connect(self.on_global_notice)
        self.network_client.leave_notice_received.connect(self.on_global_notice)
        self.network_client.directory_updated.connect(self.on_directory_updated)
        self.network_client.admin_response_received.connect(self.on_admin_response)
        self.network_client.latency_updated.connect(self.on_latency_updated)
        self.network_client.error_received.connect(self.show_error)
        self._signals_connected = True

    def disconnect_signals(self):
        if not self._signals_connected:
            return
        signal_slots = [
            (self.network_client.public_message_received, self.on_public_message),
            (self.network_client.private_message_received, self.on_private_message),
            (self.network_client.room_message_received, self.on_room_message),
            (self.network_client.file_message_received, self.on_file_message),
            (self.network_client.typing_received, self.on_typing_received),
            (self.network_client.history_received, self.on_history_received),
            (self.network_client.receipt_updated, self.on_receipt_updated),
            (self.network_client.reaction_updated, self.on_reaction_updated),
            (self.network_client.room_joined, self.on_room_joined),
            (self.network_client.room_left, self.on_room_left),
            (self.network_client.room_notice_received, self.on_room_notice),
            (self.network_client.room_list_received, self.update_room_list),
            (self.network_client.join_notice_received, self.on_global_notice),
            (self.network_client.leave_notice_received, self.on_global_notice),
            (self.network_client.directory_updated, self.on_directory_updated),
            (self.network_client.admin_response_received, self.on_admin_response),
            (self.network_client.latency_updated, self.on_latency_updated),
            (self.network_client.error_received, self.show_error),
        ]
        for sig, slot in signal_slots:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._signals_connected = False

    def cleanup_view(self):
        self._closing_programmatically = True
        self._ping_timer.stop()
        self._typing_idle_timer.stop()
        if self._inspector_dialog is not None:
            self._inspector_dialog.close()
            self._inspector_dialog = None
        self.disconnect_signals()

    def cleanup_and_close(self):
        self.cleanup_view()
        self.close()

    def closeEvent(self, event):
        self._ping_timer.stop()
        self._typing_idle_timer.stop()
        if self._inspector_dialog is not None:
            self._inspector_dialog.close()
            self._inspector_dialog = None
        self.disconnect_signals()
        if not self._closing_programmatically and self.network_client.connected:
            self.network_client.logout()
        super().closeEvent(event)

    def eventFilter(self, obj, event):
        if obj is self.message_input and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (
                event.modifiers() & Qt.ShiftModifier
            ):
                self.send_message()
                return True
        return super().eventFilter(obj, event)

    # --- Theme, Telemetry & Inspector ---
    def toggle_theme(self):
        self.current_theme = "dark" if self.current_theme == "light" else "light"
        apply_theme(QApplication.instance(), self.current_theme)
        self.theme_btn.setText("Dark" if self.current_theme == "light" else "Light")

    def _send_heartbeat(self):
        if self.network_client.connected and self.network_client.is_authenticated:
            self.network_client.send_ping()

    def on_latency_updated(self, rtt_ms):
        prefix = "● TLS" if self.network_client.tls_enabled else "● Connected"
        self.status_chip.setText(f"{prefix} · {rtt_ms:.0f} ms")

    def show_network_inspector(self, tab_index=0):
        if self._inspector_dialog is None:
            self._inspector_dialog = NetworkInspectorDialog(
                self.network_client,
                online_count_fn=lambda: len(self.online_users),
                room_count_fn=lambda: len(self.all_rooms),
                initial_tab=tab_index,
                parent=self,
            )
            self._inspector_dialog.finished.connect(self._clear_inspector_ref)
        else:
            self._inspector_dialog.tabs.setCurrentIndex(tab_index)
        self._inspector_dialog.refresh_stats()
        self._inspector_dialog.show()
        self._inspector_dialog.raise_()

    def _clear_inspector_ref(self):
        self._inspector_dialog = None

    # --- Reply & Reaction Callbacks ---
    def set_reply_target(self, reply_info):
        self._pending_reply = reply_info
        sender = reply_info.get("sender") or "message"
        preview = (reply_info.get("preview") or "")[:90]
        self.reply_banner_label.setText(f"Replying to {sender}: {preview}")
        self.reply_banner.show()
        self.message_input.setFocus()

    def clear_reply(self):
        self._pending_reply = None
        self.reply_banner.hide()

    def send_reaction(self, message_id, emoji):
        self.network_client.send_reaction(message_id, emoji)

    # --- Search & Emoji ---
    def _focus_search(self):
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _on_search_changed(self, text):
        self._search_query = text.strip().lower()
        self._render_conversation(self._active_key())

    def _show_emoji_picker(self):
        menu = QMenu(self)
        grid_widget = QWidget()
        grid_widget.setObjectName("listItemWidget")
        grid_layout = QVBoxLayout(grid_widget)
        grid_layout.setContentsMargins(10, 8, 10, 10)
        grid_layout.setSpacing(6)

        header = QLabel("Pick an emoji")
        header.setObjectName("emojiPickerHeader")
        grid_layout.addWidget(header)

        for row_start in range(0, len(QUICK_EMOJIS), 6):
            row = QHBoxLayout()
            row.setSpacing(4)
            for emoji in QUICK_EMOJIS[row_start : row_start + 6]:
                btn = QPushButton(emoji)
                btn.setObjectName("emojiCellButton")
                btn.setFixedSize(44, 44)
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, e=emoji, m=menu: self._insert_emoji(e, m))
                row.addWidget(btn)
            grid_layout.addLayout(row)

        action = QWidgetAction(menu)
        action.setDefaultWidget(grid_widget)
        menu.addAction(action)
        menu.adjustSize()
        pos = self.emoji_btn.mapToGlobal(self.emoji_btn.rect().topLeft())
        pos.setY(pos.y() - menu.sizeHint().height() - 6)
        menu.exec(pos)

    def _insert_emoji(self, emoji, menu):
        self.message_input.insertPlainText(emoji)
        menu.close()
        self.message_input.setFocus()

    # --- Typing Indicator Outgoing ---
    def _on_composer_text_changed(self):
        text = self.message_input.toPlainText().strip()
        if not text or text.startswith("/"):
            self._stop_typing()
            return

        now = time.monotonic()
        if not self._is_currently_typing or (now - self._last_typing_sent) >= 1.5:
            self._is_currently_typing = True
            self._last_typing_sent = now
            self._send_typing_state(True)
        self._typing_idle_timer.start()

    def _stop_typing(self):
        self._typing_idle_timer.stop()
        if self._is_currently_typing:
            self._is_currently_typing = False
            self._send_typing_state(False)

    def _send_typing_state(self, is_typing):
        self.network_client.send_typing(
            chat_type=self.target_mode,
            is_typing=is_typing,
            target=self.target_name if self.target_mode == "private" else None,
            room=self.target_name if self.target_mode == "room" else None,
        )

    def _refresh_typing_indicator(self):
        active_typers = sorted(self.typing_users.get(self._active_key(), set()))
        if not active_typers:
            self.typing_label.hide()
            return
        if len(active_typers) == 1:
            text = f"{active_typers[0]} is typing..."
        elif len(active_typers) == 2:
            text = f"{active_typers[0]} and {active_typers[1]} are typing..."
        else:
            text = f"{active_typers[0]}, {active_typers[1]} and {len(active_typers) - 2} others are typing..."
        self.typing_label.setText(text)
        self.typing_label.show()

    # --- Context Menus ---
    def _show_user_context_menu(self, pos):
        item = self.user_list.itemAt(pos)
        if not item:
            return
        target = item.data(Qt.UserRole)
        if not target or target == self.username:
            return

        menu = QMenu(self)
        dm_action = menu.addAction(f"Message {target}")
        kick_action = None
        ban_action = None
        if self.is_admin:
            menu.addSeparator()
            if target in self.online_users:
                kick_action = menu.addAction(f"Kick {target}")
            ban_action = menu.addAction(f"Ban {target}...")

        chosen = menu.exec(self.user_list.mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == dm_action:
            self._switch_conversation("private", target)
        elif kick_action and chosen == kick_action:
            self.network_client.send_kick(target)
        elif ban_action and chosen == ban_action:
            reason, ok = QInputDialog.getText(
                self,
                f"Ban {target}",
                f"Reason for banning {target}:",
                text="Violation of chat rules",
            )
            if ok:
                self.network_client.send_ban(target, reason.strip() or "No reason provided")

    def _show_room_context_menu(self, pos):
        item = self.room_list.itemAt(pos)
        if not item:
            return
        room = item.data(Qt.UserRole)
        if not room:
            return

        menu = QMenu(self)
        if room in self.joined_rooms:
            open_action = menu.addAction(f"Open #{room}")
            leave_action = None
            if room != DEFAULT_ROOM:
                leave_action = menu.addAction(f"Leave #{room}")
            chosen = menu.exec(self.room_list.mapToGlobal(pos))
            if chosen == open_action:
                self._switch_conversation("room", room)
            elif leave_action and chosen == leave_action:
                self.controller.leave_room(room)
        else:
            join_action = menu.addAction(f"Join #{room}")
            chosen = menu.exec(self.room_list.mapToGlobal(pos))
            if chosen == join_action:
                self.controller.join_room(room)

    # --- Conversation Management ---
    def _active_key(self):
        return (self.target_mode, self.target_name)

    def _refresh_public_btn_style(self):
        is_active = self.target_mode == "public"
        unread = self.unread_counts.get(("public", None), 0)
        label = "  Public Chat" if unread == 0 else f"  Public Chat  ({unread})"
        self.public_btn.setText(label)
        self.public_btn.setProperty("active", is_active)
        self.public_btn.style().unpolish(self.public_btn)
        self.public_btn.style().polish(self.public_btn)

    def _update_private_header(self, peer):
        is_online = peer in self.online_users
        has_e2ee = self.network_client.has_e2ee_with(peer)
        fp = self.network_client.peer_fingerprint(peer)

        if has_e2ee:
            self.e2ee_badge.setText("E2EE")
            self.e2ee_badge.setToolTip(
                f"End-to-End Encrypted (2048-bit DH + HMAC-SHA256)\n"
                f"Peer Key Fingerprint: {fp}"
            )
            self.e2ee_badge.show()
        else:
            self.e2ee_badge.hide()

        state_txt = "Online" if is_online else "Offline · Messages delivered on reconnect"
        self.chat_subtitle.setText(f"Private direct message · {state_txt}")

    def _switch_conversation(self, mode, name):
        self._stop_typing()
        self.clear_reply()
        self.target_mode = mode
        self.target_name = name
        key = (mode, name)
        self.conversations.setdefault(key, [])
        self.unread_counts.pop(key, None)

        if key not in self.loaded_histories:
            self.loaded_histories.add(key)
            if mode == "private" and name:
                self.network_client.request_history("private", target=name)
            elif mode == "room" and name:
                self.network_client.request_history("room", room=name)

        if mode == "public":
            self.room_list.clearSelection()
            self.user_list.clearSelection()
            self.e2ee_badge.hide()
            self.chat_title.setText("Public Chat")
            self.chat_subtitle.setText("Everyone online can see messages here")
            self.context_label.setText("Messaging Public Chat")
            self.message_input.setPlaceholderText("Message everyone online...")
        elif mode == "room":
            self.user_list.clearSelection()
            self.e2ee_badge.hide()
            self.chat_title.setText(f"# {name}")
            self.chat_subtitle.setText(f"Group room · Shared messages in #{name}")
            self.context_label.setText(f"Messaging #{name}")
            self.message_input.setPlaceholderText(f"Message #{name}...")
        elif mode == "private":
            self.room_list.clearSelection()
            self.chat_title.setText(f"{name}")
            self._update_private_header(name)
            self.context_label.setText(
                f"End-to-End Encrypted DM to {name}"
                if self.network_client.has_e2ee_with(name)
                else f"Private message to {name}"
            )
            self.message_input.setPlaceholderText(f"Send a private message to {name}...")
            self.network_client.send_mark_read(name)

        self._refresh_public_btn_style()
        self._rebuild_sidebar_lists()
        self._render_conversation(key)
        self._refresh_typing_indicator()
        self.message_input.setFocus()

    def _clear_messages_view(self):
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _entry_matches_search(self, entry):
        if not self._search_query:
            return True
        if entry["kind"] == "notice":
            return False
        haystack = " ".join(
            [
                entry.get("sender") or "",
                entry.get("message") or "",
                (entry.get("attachment") or {}).get("filename") or "",
            ]
        ).lower()
        return self._search_query in haystack

    def _render_conversation(self, key):
        self._clear_messages_view()
        shown = 0
        for entry in self.conversations.get(key, []):
            if self._entry_matches_search(entry):
                self._append_entry_widget(entry)
                shown += 1

        if self._search_query and shown == 0:
            self._append_entry_widget(
                {"kind": "notice", "text": f"No messages matching '{self.search_input.text()}'"}
            )
        QTimer.singleShot(0, self._scroll_to_bottom)

    def _append_entry_widget(self, entry):
        if entry["kind"] == "notice":
            row = QWidget()
            row.setObjectName("listItemWidget")
            row.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(8, 6, 8, 6)
            notice = QLabel(entry["text"])
            notice.setObjectName("systemNotice")
            notice.setAlignment(Qt.AlignCenter)
            notice.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            row_layout.addStretch()
            row_layout.addWidget(notice)
            row_layout.addStretch()
            self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
        else:
            bubble = MessageBubble(
                sender=entry["sender"],
                message=entry["message"],
                alignment="right" if entry["own"] else "left",
                meta_text=entry["timestamp"],
                attachment=entry.get("attachment"),
                message_id=entry.get("message_id"),
                reply_to=entry.get("reply_to"),
                reactions=entry.get("reactions"),
                encrypted=bool(entry.get("encrypted", False)),
                receipt_status=entry.get("status"),
                current_username=self.username,
                on_reply=self.set_reply_target,
                on_react=self.send_reaction,
            )
            self.messages_layout.insertWidget(self.messages_layout.count() - 1, bubble)

    def _record_entry(self, key, entry):
        self.conversations.setdefault(key, []).append(entry)
        if key == self._active_key():
            if self._entry_matches_search(entry):
                self._append_entry_widget(entry)
                QTimer.singleShot(0, self._scroll_to_bottom)
        elif entry["kind"] == "message" and not entry["own"]:
            self.unread_counts[key] = self.unread_counts.get(key, 0) + 1
            self._refresh_public_btn_style()
            self._rebuild_sidebar_lists()

    def _scroll_to_bottom(self):
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    # --- User Actions ---
    def activate_public_mode(self, announce=False):
        self._switch_conversation("public", None)
        if announce:
            self.add_notice_to_active("Switched to Public Chat")

    def prompt_join_room(self):
        room_name, ok = QInputDialog.getText(
            self,
            "Join or Create Room",
            "Enter room name:",
        )
        if ok and room_name.strip():
            self.controller.join_room(room_name.strip())

    def select_room(self, item):
        room_name = item.data(Qt.UserRole)
        if not room_name:
            return
        if room_name not in self.joined_rooms:
            self.controller.join_room(room_name)
        else:
            self._switch_conversation("room", room_name)

    def select_private_user(self, item):
        selected_user = item.data(Qt.UserRole)
        if not selected_user or selected_user == self.username:
            return
        self._switch_conversation("private", selected_user)

    def send_message(self):
        message = self.message_input.toPlainText().strip()
        if not message:
            return
        self._stop_typing()
        reply_payload = self._pending_reply
        if self.controller.send_message(
            self.target_mode, self.target_name, message, reply_to=reply_payload
        ):
            self.message_input.clear()
            self.clear_reply()

    def attach_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select File or Image to Share (Max 5 MB)",
            "",
            "All Files (*.*);;Images (*.png *.jpg *.jpeg *.gif *.webp);;Documents (*.pdf *.txt *.docx *.zip)",
        )
        if not file_path:
            return
        caption = self.message_input.toPlainText().strip()
        self._stop_typing()
        if self.controller.send_file(self.target_mode, self.target_name, file_path, caption=caption):
            if caption:
                self.message_input.clear()

    def handle_logout(self):
        reply = QMessageBox.question(
            self,
            "Sign Out",
            "Are you sure you want to sign out of VibeChat?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self._closing_programmatically = True
            self.network_client.logout()

    # --- Sidebar Helpers ---
    def add_notice_to_conversation(self, key, text):
        if not text:
            return
        self._record_entry(key, {"kind": "notice", "text": text})

    def add_notice_to_active(self, text):
        self.add_notice_to_conversation(self._active_key(), text)

    def _rebuild_sidebar_lists(self):
        self.room_list.blockSignals(True)
        self.room_list.clear()
        for room in self.all_rooms:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, room)
            unread = self.unread_counts.get(("room", room), 0)
            widget = RoomListItem(
                room,
                joined=(room in self.joined_rooms),
                unread_count=unread,
            )
            item.setSizeHint(widget.sizeHint())
            self.room_list.addItem(item)
            self.room_list.setItemWidget(item, widget)
            if self.target_mode == "room" and self.target_name == room:
                item.setSelected(True)
        self.room_list.blockSignals(False)

        self.user_section_label.setText(
            f"USERS ({len(self.online_users)} ONLINE · {len(self.offline_users)} OFFLINE)"
            if self.offline_users
            else f"ONLINE USERS ({len(self.online_users)})"
        )
        self.user_list.blockSignals(True)
        self.user_list.clear()

        for user in self.online_users:
            self._add_user_sidebar_row(user, is_online=True)
        for user in self.offline_users:
            if user not in self.online_users:
                self._add_user_sidebar_row(user, is_online=False)

        self.user_list.blockSignals(False)

    def _add_user_sidebar_row(self, user, is_online):
        item = QListWidgetItem()
        item.setData(Qt.UserRole, user)
        unread = self.unread_counts.get(("private", user), 0)
        widget = UserListItem(
            user,
            is_self=(user == self.username),
            is_online=is_online,
            unread_count=unread,
        )
        item.setSizeHint(widget.sizeHint())
        self.user_list.addItem(item)
        self.user_list.setItemWidget(item, widget)
        if self.target_mode == "private" and self.target_name == user:
            item.setSelected(True)

    # --- History Helper ---
    def _ingest_history_rows(self, key, rows):
        existing = self.conversations.setdefault(key, [])
        existing_ids = {
            e.get("message_id") for e in existing if e.get("message_id") is not None
        }
        history_entries = []
        for row in rows:
            mid = row.get("id")
            if mid is not None and mid in existing_ids:
                continue

            sender = row.get("sender", "Unknown")
            is_own = sender == self.username
            recipient = row.get("recipient")
            raw_content = row.get("content", "")
            encrypted = bool(row.get("is_encrypted", False))

            if key[0] == "private":
                peer = recipient if is_own else sender
                content, was_enc = self.network_client.decrypt_dm_text(peer, raw_content)
                encrypted = encrypted or was_enc
                display_sender = f"You → {recipient}" if (is_own and recipient) else sender
                receipt_status = row.get("status") if is_own else None
            else:
                content = raw_content
                display_sender = "You" if is_own else sender
                receipt_status = None

            attachment = None
            if row.get("attachment_name"):
                attachment = {
                    "filename": row["attachment_name"],
                    "file_size": row.get("attachment_size") or 0,
                    "file_data": None,
                }

            history_entries.append(
                {
                    "kind": "message",
                    "message_id": mid,
                    "sender": display_sender,
                    "message": content,
                    "own": is_own,
                    "timestamp": row.get("sent_time") or "",
                    "attachment": attachment,
                    "reply_to": row.get("reply_to"),
                    "reactions": row.get("reactions") or {},
                    "encrypted": encrypted,
                    "status": receipt_status,
                }
            )
        self.conversations[key] = history_entries + existing

    # --- Incoming Network Handlers ---
    def update_user_list(self, users):
        self.online_users = list(users)
        online_set = set(self.online_users)
        self.offline_users = [u for u in self.offline_users if u not in online_set]
        for key in list(self.typing_users.keys()):
            self.typing_users[key] &= online_set
        self._refresh_typing_indicator()
        self._rebuild_sidebar_lists()
        if self.target_mode == "private" and self.target_name:
            self._update_private_header(self.target_name)

    def on_directory_updated(self, packet):
        self.online_users = list(packet.get("users") or [])
        self.offline_users = list(packet.get("offline_users") or [])
        self.update_user_list(self.online_users)

    def update_room_list(self, rooms):
        self.all_rooms = list(rooms)
        self._rebuild_sidebar_lists()

    def on_history_received(self, packet):
        chat_type = packet.get("chat_type")
        messages = packet.get("messages") or []
        if chat_type == "public":
            key = ("public", None)
        elif chat_type == "room":
            key = ("room", packet.get("room"))
        elif chat_type == "private":
            key = ("private", packet.get("target"))
        else:
            return

        if not messages:
            return
        self._ingest_history_rows(key, messages)
        if key == self._active_key():
            self._render_conversation(key)

    def on_receipt_updated(self, packet):
        peer = packet.get("peer")
        new_status = packet.get("status")
        msg_ids = set(packet.get("message_ids") or [])
        if not peer or not new_status or not msg_ids:
            return

        key = ("private", peer)
        changed = False
        for entry in self.conversations.get(key, []):
            if entry.get("message_id") in msg_ids:
                entry["status"] = new_status
                changed = True

        if changed and key == self._active_key():
            self._render_conversation(key)

    def on_reaction_updated(self, packet):
        msg_id = packet.get("message_id")
        reactions = packet.get("reactions") or {}
        chat_type = packet.get("chat_type")

        if chat_type == "public":
            key = ("public", None)
        elif chat_type == "room":
            key = ("room", packet.get("room"))
        elif chat_type == "private":
            msg_sender = packet.get("msg_sender")
            msg_recipient = packet.get("msg_recipient")
            peer = msg_recipient if msg_sender == self.username else msg_sender
            key = ("private", peer)
        else:
            return

        changed = False
        for entry in self.conversations.get(key, []):
            if entry.get("message_id") == msg_id:
                entry["reactions"] = reactions
                changed = True
                break

        if changed and key == self._active_key():
            self._render_conversation(key)

    def on_room_joined(self, packet):
        room = packet.get("room")
        if not room:
            return
        self.joined_rooms.add(room)
        if room not in self.all_rooms:
            self.all_rooms.append(room)
            self.all_rooms.sort()

        key = ("room", room)
        history = packet.get("history") or []
        if key not in self.loaded_histories:
            self.loaded_histories.add(key)
            if history:
                self._ingest_history_rows(key, history)

        self._switch_conversation("room", room)
        self.add_notice_to_conversation(
            key,
            packet.get("message") or f"Joined room #{room}.",
        )

    def on_room_left(self, packet):
        room = packet.get("room")
        if not room:
            return
        self.joined_rooms.discard(room)
        if self.target_mode == "room" and self.target_name == room:
            self.activate_public_mode(announce=False)
        else:
            self._rebuild_sidebar_lists()
        self.add_notice_to_conversation(("public", None), f"You left #{room}.")

    def on_room_notice(self, packet):
        room = packet.get("room")
        text = packet.get("message", "")
        if room and text:
            self.add_notice_to_conversation(("room", room), text)

    def on_global_notice(self, text):
        self.add_notice_to_conversation(("public", None), text)

    def on_typing_received(self, packet):
        sender = packet.get("sender")
        if not sender or sender == self.username:
            return
        chat_type = packet.get("chat_type")
        is_typing = bool(packet.get("is_typing", False))

        if chat_type == "public":
            key = ("public", None)
        elif chat_type == "room":
            key = ("room", packet.get("room"))
        elif chat_type == "private":
            key = ("private", sender)
        else:
            return

        typers = self.typing_users.setdefault(key, set())
        if is_typing:
            typers.add(sender)
        else:
            typers.discard(sender)

        if key == self._active_key():
            self._refresh_typing_indicator()

    def on_public_message(self, packet):
        sender = packet.get("sender", "Unknown")
        is_own = sender == self.username
        timestamp = packet.get("timestamp") or datetime.now().strftime("%H:%M")
        self.typing_users.get(("public", None), set()).discard(sender)
        if self._active_key() == ("public", None):
            self._refresh_typing_indicator()
        self._record_entry(
            ("public", None),
            {
                "kind": "message",
                "message_id": packet.get("message_id"),
                "sender": "You" if is_own else sender,
                "message": packet.get("message", ""),
                "own": is_own,
                "timestamp": timestamp,
                "reply_to": packet.get("reply_to"),
                "reactions": packet.get("reactions") or {},
            },
        )

    def on_room_message(self, packet):
        room = packet.get("room")
        if not room:
            return
        sender = packet.get("sender", "Unknown")
        is_own = sender == self.username
        timestamp = packet.get("timestamp") or datetime.now().strftime("%H:%M")
        key = ("room", room)
        self.typing_users.get(key, set()).discard(sender)
        if self._active_key() == key:
            self._refresh_typing_indicator()
        self._record_entry(
            key,
            {
                "kind": "message",
                "message_id": packet.get("message_id"),
                "sender": "You" if is_own else sender,
                "message": packet.get("message", ""),
                "own": is_own,
                "timestamp": timestamp,
                "reply_to": packet.get("reply_to"),
                "reactions": packet.get("reactions") or {},
            },
        )

    def on_private_message(self, packet):
        sender = packet.get("sender", "Unknown")
        target = packet.get("target", "")
        is_own = sender == self.username
        peer = target if is_own else sender
        timestamp = packet.get("timestamp") or datetime.now().strftime("%H:%M")

        raw_msg = packet.get("message", "")
        plain_msg, was_enc = self.network_client.decrypt_dm_text(peer, raw_msg)
        encrypted = bool(packet.get("encrypted", False)) or was_enc

        key = ("private", peer)
        self.typing_users.get(key, set()).discard(sender)
        if self._active_key() == key:
            self._refresh_typing_indicator()
            if not is_own:
                self.network_client.send_mark_read(peer)

        self._record_entry(
            key,
            {
                "kind": "message",
                "message_id": packet.get("message_id"),
                "sender": f"You → {peer}" if is_own else sender,
                "message": plain_msg,
                "own": is_own,
                "timestamp": timestamp,
                "reply_to": packet.get("reply_to"),
                "reactions": packet.get("reactions") or {},
                "encrypted": encrypted,
                "status": packet.get("status") if is_own else None,
            },
        )

    def on_file_message(self, packet):
        chat_type = packet.get("chat_type", "public")
        sender = packet.get("sender", "Unknown")
        is_own = sender == self.username
        timestamp = packet.get("timestamp") or datetime.now().strftime("%H:%M")

        if chat_type == "public":
            key = ("public", None)
            display_sender = "You" if is_own else sender
        elif chat_type == "room":
            room = packet.get("room")
            if not room:
                return
            key = ("room", room)
            display_sender = "You" if is_own else sender
        elif chat_type == "private":
            target = packet.get("target", "")
            peer = target if is_own else sender
            key = ("private", peer)
            display_sender = f"You → {peer}" if is_own else sender
        else:
            return

        attachment = {
            "filename": packet.get("filename", "attachment"),
            "file_size": packet.get("file_size", 0),
            "file_data": packet.get("file_data"),
        }
        self._record_entry(
            key,
            {
                "kind": "message",
                "message_id": packet.get("message_id"),
                "sender": display_sender,
                "message": packet.get("message", ""),
                "own": is_own,
                "timestamp": timestamp,
                "attachment": attachment,
                "reactions": packet.get("reactions") or {},
                "status": packet.get("status") if (chat_type == "private" and is_own) else None,
            },
        )

    def on_admin_response(self, packet):
        msg = packet.get("message", "")
        if msg:
            self.add_notice_to_active(f"[Admin] {msg}")

    def show_error(self, message):
        QMessageBox.warning(self, "VibeChat", message)
