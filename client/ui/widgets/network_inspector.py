# client/ui/widgets/network_inspector.py

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from client.ui.widgets.message_bubble import format_file_size


def _format_uptime(seconds):
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class NetworkInspectorDialog(QDialog):
    """Live TCP/TLS telemetry & real-time NDJSON Packet Log dialog."""

    def __init__(
        self,
        network_client,
        online_count_fn,
        room_count_fn,
        initial_tab=0,
        parent=None,
    ):
        super().__init__(parent)
        self.network_client = network_client
        self.online_count_fn = online_count_fn
        self.room_count_fn = room_count_fn
        self._filter_text = ""

        self.setWindowTitle("VibeChat - Network Inspector & Packet Log")
        self.resize(620, 480)
        self.setMinimumSize(540, 430)
        self.build_ui()
        self.tabs.setCurrentIndex(initial_tab)

        self.refresh_stats()
        self._populate_packet_log()
        self.network_client.packet_logged.connect(self._on_packet_logged)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh_stats)
        self._timer.start()

    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        header = QLabel("Network Inspector & Protocol Sniffer")
        header.setObjectName("chatTitle")
        sub = QLabel("Inspect live TCP/TLS metrics, E2EE key fingerprint, and raw TX/RX frames")
        sub.setObjectName("chatSubtitle")

        self.tabs = QTabWidget()

        # --- TAB 1: TELEMETRY ---
        telemetry_tab = QWidget()
        t_layout = QVBoxLayout(telemetry_tab)
        t_layout.setContentsMargins(8, 8, 8, 8)
        t_layout.setSpacing(10)

        grid = QGridLayout()
        grid.setSpacing(10)

        self.value_labels = {}
        cards = [
            ("endpoint", "SERVER ENDPOINT", 0, 0),
            ("transport", "TRANSPORT LAYER", 0, 1),
            ("latency", "ROUND-TRIP LATENCY", 1, 0),
            ("uptime", "SESSION UPTIME", 1, 1),
            ("packets", "PACKETS (TX / RX)", 2, 0),
            ("bytes", "THROUGHPUT (TX / RX)", 2, 1),
            ("presence", "ACTIVE PRESENCE", 3, 0),
            ("e2ee", "MY E2EE KEY FINGERPRINT", 3, 1),
        ]

        for key, title, row, col in cards:
            card = QFrame()
            card.setObjectName("inspectorCard")
            c_layout = QVBoxLayout(card)
            c_layout.setContentsMargins(12, 10, 12, 10)
            c_layout.setSpacing(4)

            t_lbl = QLabel(title)
            t_lbl.setObjectName("miniStatTitle")
            v_lbl = QLabel("--")
            v_lbl.setObjectName("inspectorValue")
            v_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.value_labels[key] = v_lbl

            c_layout.addWidget(t_lbl)
            c_layout.addWidget(v_lbl)
            grid.addWidget(card, row, col)

        t_layout.addLayout(grid)
        t_layout.addStretch()

        # --- TAB 2: LIVE PACKET LOG ---
        log_tab = QWidget()
        l_layout = QVBoxLayout(log_tab)
        l_layout.setContentsMargins(8, 8, 8, 8)
        l_layout.setSpacing(8)

        filter_row = QHBoxLayout()
        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText("Filter by type or text (e.g. private_message, ping, TX)...")
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.textChanged.connect(self._on_filter_changed)

        clear_btn = QPushButton("Clear Log")
        clear_btn.setObjectName("smallActionButton")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_log)

        filter_row.addWidget(self.filter_input, stretch=1)
        filter_row.addWidget(clear_btn)

        self.packet_view = QPlainTextEdit()
        self.packet_view.setObjectName("packetLogView")
        self.packet_view.setReadOnly(True)

        l_layout.addLayout(filter_row)
        l_layout.addWidget(self.packet_view, stretch=1)

        self.tabs.addTab(telemetry_tab, "Live Telemetry")
        self.tabs.addTab(log_tab, "Packet Log (TX / RX)")

        # Bottom actions
        btn_row = QHBoxLayout()
        ping_btn = QPushButton("Ping Server Now")
        ping_btn.setObjectName("smallActionButton")
        ping_btn.setCursor(Qt.PointingHandCursor)
        ping_btn.clicked.connect(self._trigger_ping)

        close_btn = QPushButton("Close")
        close_btn.setObjectName("primaryButton")
        close_btn.setFixedWidth(110)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)

        btn_row.addWidget(ping_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)

        root.addWidget(header)
        root.addWidget(sub)
        root.addWidget(self.tabs, stretch=1)
        root.addLayout(btn_row)

    def _trigger_ping(self):
        self.network_client.send_ping()
        QTimer.singleShot(150, self.refresh_stats)

    def _format_log_line(self, entry):
        return (
            f"[{entry['time']}] {entry['direction']}  "
            f"{entry['type']:<16} ({entry['bytes']:>4} B)  {entry['summary']}"
        )

    def _matches_filter(self, line):
        if not self._filter_text:
            return True
        return self._filter_text in line.lower()

    def _populate_packet_log(self):
        self.packet_view.clear()
        for entry in self.network_client.get_packet_log():
            line = self._format_log_line(entry)
            if self._matches_filter(line):
                self.packet_view.appendPlainText(line)

    def _on_packet_logged(self, entry):
        line = self._format_log_line(entry)
        if self._matches_filter(line):
            self.packet_view.appendPlainText(line)

    def _on_filter_changed(self, text):
        self._filter_text = text.strip().lower()
        self._populate_packet_log()

    def _clear_log(self):
        self.network_client.clear_packet_log()
        self.packet_view.clear()

    def refresh_stats(self):
        stats = self.network_client.get_network_stats()
        self.value_labels["endpoint"].setText(f"{stats['host']}:{stats['port']}")
        self.value_labels["transport"].setText(
            "TLS Encrypted (TCP)" if stats["tls"] else "Plain TCP Socket"
        )
        rtt = stats["latency_ms"]
        self.value_labels["latency"].setText(
            f"{rtt:.1f} ms" if rtt is not None else "Measuring..."
        )
        self.value_labels["uptime"].setText(_format_uptime(stats["uptime_sec"]))
        self.value_labels["packets"].setText(
            f"{stats['packets_sent']} / {stats['packets_received']}"
        )
        self.value_labels["bytes"].setText(
            f"{format_file_size(stats['bytes_sent'])} / {format_file_size(stats['bytes_received'])}"
        )
        self.value_labels["presence"].setText(
            f"{self.online_count_fn()} users · {self.room_count_fn()} rooms"
        )
        self.value_labels["e2ee"].setText(stats.get("e2ee_fingerprint") or "N/A")

    def closeEvent(self, event):
        self._timer.stop()
        try:
            self.network_client.packet_logged.disconnect(self._on_packet_logged)
        except (RuntimeError, TypeError):
            pass
        super().closeEvent(event)
