# client/ui/widgets/user_list_item.py

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class UserListItem(QWidget):
    def __init__(self, username, is_self=False, is_online=True, unread_count=0):
        super().__init__()
        self.setObjectName("listItemWidget")
        self.setMinimumHeight(52)

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(10)

        avatar = QFrame()
        avatar.setObjectName("userAvatar")
        avatar.setFixedSize(36, 36)

        initials = QLabel((username[:1] or "?").upper())
        initials.setObjectName("userAvatarText")
        initials.setAlignment(Qt.AlignCenter)

        avatar_layout = QVBoxLayout(avatar)
        avatar_layout.setContentsMargins(0, 0, 0, 0)
        avatar_layout.addWidget(initials)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)

        name_label = QLabel(username)
        name_label.setObjectName("userItemTitle")

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(4)

        dot = QLabel("●")
        dot.setObjectName("onlineDot" if is_online else "offlineDot")
        if is_self:
            status_text = "You"
        elif is_online:
            status_text = "Online"
        else:
            status_text = "Offline · DM"
        status_label = QLabel(status_text)
        status_label.setObjectName("userItemSubtitle")
        status_row.addWidget(dot)
        status_row.addWidget(status_label)
        status_row.addStretch()

        text_layout.addWidget(name_label)
        text_layout.addLayout(status_row)

        root.addWidget(avatar)
        root.addLayout(text_layout)
        root.addStretch()

        if unread_count > 0:
            badge = QLabel(str(unread_count) if unread_count < 100 else "99+")
            badge.setObjectName("unreadBadge")
            badge.setAlignment(Qt.AlignCenter)
            badge.setFixedHeight(22)
            badge.setMinimumWidth(22)
            root.addWidget(badge, alignment=Qt.AlignVCenter)
