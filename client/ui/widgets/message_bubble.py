# client/ui/widgets/message_bubble.py

import base64
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
REACTION_CHOICES = ["👍", "❤️", "🔥", "😂", "🎉"]


def format_file_size(num_bytes):
    if not num_bytes or num_bytes < 0:
        return "0 B"
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


class MessageBubble(QWidget):
    def __init__(
        self,
        sender,
        message,
        alignment="left",
        meta_text="",
        attachment=None,
        message_id=None,
        reply_to=None,
        reactions=None,
        encrypted=False,
        receipt_status=None,
        current_username=None,
        on_reply=None,
        on_react=None,
    ):
        super().__init__()
        self.sender_name = sender
        self.message_text = message or ""
        self.attachment = attachment
        self.message_id = message_id
        self.current_username = current_username
        self.on_reply = on_reply
        self.on_react = on_react

        self.setObjectName("listItemWidget")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 4, 10, 4)
        outer.setSpacing(3)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)

        bubble = QFrame()
        bubble.setObjectName(
            "messageBubbleOwn" if alignment == "right" else "messageBubbleOther"
        )
        bubble.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)

        bubble_layout = QVBoxLayout(bubble)
        bubble_layout.setContentsMargins(16, 10, 16, 10)
        bubble_layout.setSpacing(6)

        # Header row (sender + optional E2EE lock)
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(6)
        sender_label = QLabel(sender)
        sender_label.setObjectName("messageSender")
        header_row.addWidget(sender_label)
        if encrypted:
            enc_lbl = QLabel("E2EE")
            enc_lbl.setObjectName("messageMeta")
            enc_lbl.setToolTip("End-to-End Encrypted (2048-bit DH + HMAC-SHA256)")
            header_row.addWidget(enc_lbl)
        header_row.addStretch()
        bubble_layout.addLayout(header_row)

        desired_width = max(180, sender_label.fontMetrics().horizontalAdvance(sender or "") + 64)

        # Optional quoted reply box
        if isinstance(reply_to, dict) and (reply_to.get("sender") or reply_to.get("preview")):
            quote_box = QFrame()
            quote_box.setObjectName("replyQuoteBox")
            q_layout = QVBoxLayout(quote_box)
            q_layout.setContentsMargins(10, 6, 10, 6)
            q_layout.setSpacing(2)

            q_sender = QLabel(f"Replying to {reply_to.get('sender') or 'message'}")
            q_sender.setObjectName("replyQuoteSender")
            q_preview = QLabel((reply_to.get("preview") or "")[:110])
            q_preview.setObjectName("replyQuoteText")
            q_preview.setWordWrap(True)
            q_layout.addWidget(q_sender)
            q_layout.addWidget(q_preview)
            bubble_layout.addWidget(quote_box)
            desired_width = max(desired_width, 260)

        # Optional attachment preview / download card
        if attachment and attachment.get("filename"):
            att_widget = self._build_attachment_widget(attachment)
            bubble_layout.addWidget(att_widget)
            desired_width = max(desired_width, 300)

        if self.message_text:
            message_label = QLabel(self.message_text)
            message_label.setWordWrap(True)
            message_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            message_label.setObjectName("messageText")

            fm = message_label.fontMetrics()
            lines = self.message_text.splitlines() or [""]
            max_line_px = max(fm.horizontalAdvance(line) for line in lines)
            desired_width = max(desired_width, max_line_px + 44)
            bubble_layout.addWidget(message_label)

        bubble.setMinimumWidth(min(480, desired_width))
        bubble.setMaximumWidth(520)

        # Footer row (timestamp + delivery/read receipt)
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(5)
        meta_row.addStretch()

        meta_label = QLabel(meta_text)
        meta_label.setObjectName("messageMeta")
        meta_row.addWidget(meta_label)

        if alignment == "right" and receipt_status:
            if receipt_status == "read":
                tick = QLabel("✓✓")
                tick.setObjectName("receiptRead")
                tick.setToolTip("Read")
            elif receipt_status == "delivered":
                tick = QLabel("✓✓")
                tick.setObjectName("messageMeta")
                tick.setToolTip("Delivered")
            else:
                tick = QLabel("✓")
                tick.setObjectName("messageMeta")
                tick.setToolTip("Sent (stored for offline delivery)")
            meta_row.addWidget(tick)

        bubble_layout.addLayout(meta_row)

        if alignment == "right":
            row.addStretch()
            row.addWidget(bubble)
        else:
            row.addWidget(bubble)
            row.addStretch()

        outer.addLayout(row)

        # Optional reactions bar underneath the bubble
        if reactions:
            react_row = QHBoxLayout()
            react_row.setContentsMargins(4, 0, 4, 0)
            react_row.setSpacing(5)
            if alignment == "right":
                react_row.addStretch()

            for emoji, users in reactions.items():
                if not users:
                    continue
                pill = QPushButton(f"{emoji} {len(users)}")
                pill.setObjectName("reactionPill")
                pill.setProperty(
                    "mine",
                    bool(self.current_username and self.current_username in users),
                )
                pill.setCursor(Qt.PointingHandCursor)
                pill.setToolTip(", ".join(users))
                if self.message_id and self.on_react:
                    pill.clicked.connect(
                        lambda _=False, e=emoji: self.on_react(self.message_id, e)
                    )
                react_row.addWidget(pill)

            if alignment != "right":
                react_row.addStretch()
            outer.addLayout(react_row)

    def _show_context_menu(self, pos):
        menu = QMenu(self)
        reply_action = None
        if self.on_reply:
            reply_action = menu.addAction("Reply")

        react_actions = {}
        if self.message_id and self.on_react:
            react_menu = menu.addMenu("React")
            for emoji in REACTION_CHOICES:
                react_actions[react_menu.addAction(emoji)] = emoji

        copy_action = None
        if self.message_text:
            menu.addSeparator()
            copy_action = menu.addAction("Copy Text")

        chosen = menu.exec(self.mapToGlobal(pos))
        if chosen is None:
            return
        if reply_action and chosen == reply_action:
            preview = self.message_text or (
                f"[{self.attachment.get('filename')}]" if self.attachment else ""
            )
            self.on_reply(
                {
                    "id": self.message_id,
                    "sender": self.sender_name,
                    "preview": preview[:140],
                }
            )
        elif chosen in react_actions:
            self.on_react(self.message_id, react_actions[chosen])
        elif copy_action and chosen == copy_action:
            QApplication.clipboard().setText(self.message_text)

    def _build_attachment_widget(self, attachment):
        container = QFrame()
        container.setObjectName("attachmentCard")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        filename = attachment.get("filename", "file")
        file_size = attachment.get("file_size") or 0
        file_data = attachment.get("file_data")
        ext = os.path.splitext(filename)[1].lower()

        if file_data and ext in IMAGE_EXTENSIONS:
            try:
                raw_bytes = base64.b64decode(file_data.encode("ascii"))
                pixmap = QPixmap()
                if pixmap.loadFromData(raw_bytes):
                    preview = QLabel()
                    preview.setAlignment(Qt.AlignCenter)
                    preview.setPixmap(
                        pixmap.scaled(
                            280,
                            190,
                            Qt.KeepAspectRatio,
                            Qt.SmoothTransformation,
                        )
                    )
                    layout.addWidget(preview)
            except Exception:
                pass

        info_row = QHBoxLayout()
        info_row.setSpacing(8)

        badge = QLabel("IMG" if ext in IMAGE_EXTENSIONS else "FILE")
        badge.setObjectName("attachmentBadge")
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(40, 26)

        meta_col = QVBoxLayout()
        meta_col.setContentsMargins(0, 0, 0, 0)
        meta_col.setSpacing(1)

        name_lbl = QLabel(filename)
        name_lbl.setObjectName("attachmentName")
        size_text = format_file_size(file_size)
        if not file_data:
            size_text = f"{size_text} · History record"
        size_lbl = QLabel(size_text)
        size_lbl.setObjectName("attachmentSize")

        meta_col.addWidget(name_lbl)
        meta_col.addWidget(size_lbl)

        info_row.addWidget(badge)
        info_row.addLayout(meta_col, stretch=1)

        if file_data:
            save_btn = QPushButton("Save")
            save_btn.setObjectName("attachmentBtn")
            save_btn.setCursor(Qt.PointingHandCursor)
            save_btn.clicked.connect(
                lambda: self._save_attachment(filename, file_data)
            )
            info_row.addWidget(save_btn)

        layout.addLayout(info_row)
        return container

    def _save_attachment(self, filename, file_data_b64):
        dest_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Attachment",
            filename,
        )
        if not dest_path:
            return
        try:
            raw = base64.b64decode(file_data_b64.encode("ascii"))
            with open(dest_path, "wb") as handle:
                handle.write(raw)
            QMessageBox.information(
                self,
                "Attachment Saved",
                f"Saved '{filename}' successfully.",
            )
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Save Failed",
                f"Could not save attachment: {exc}",
            )
