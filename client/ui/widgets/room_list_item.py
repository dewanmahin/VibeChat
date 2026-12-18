# client/ui/widgets/room_list_item.py

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class RoomListItem(QWidget):
    def __init__(self, room_name, joined=False, unread_count=0):
        super().__init__()
        self.setObjectName("listItemWidget")
        self.setMinimumHeight(48)

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(10)

        icon_frame = QFrame()
        icon_frame.setObjectName("roomAvatar")
        icon_frame.setFixedSize(32, 32)

        icon_label = QLabel("#")
        icon_label.setObjectName("roomAvatarText")
        icon_label.setAlignment(Qt.AlignCenter)

        icon_layout = QVBoxLayout(icon_frame)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)

        title = QLabel(room_name)
        title.setObjectName("roomItemTitle")

        subtitle = QLabel("Joined" if joined else "Click to join")
        subtitle.setObjectName("roomItemSubtitle")

        text_layout.addWidget(title)
        text_layout.addWidget(subtitle)

        root.addWidget(icon_frame)
        root.addLayout(text_layout)
        root.addStretch()

        if unread_count > 0:
            badge = QLabel(str(unread_count) if unread_count < 100 else "99+")
            badge.setObjectName("unreadBadge")
            badge.setAlignment(Qt.AlignCenter)
            badge.setFixedHeight(22)
            badge.setMinimumWidth(22)
            root.addWidget(badge, alignment=Qt.AlignVCenter)
