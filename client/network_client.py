# client/network_client.py

import base64
from collections import deque
from datetime import datetime
import json
import os
import socket
import ssl
import threading
import time

from PySide6.QtCore import QObject, Signal

from shared.config import BUFFER_SIZE, HOST, MAX_FILE_SIZE_BYTES, PORT, TLS_ENABLED
from shared.e2ee import (
    LocalKeyStore,
    decrypt_message,
    encrypt_message,
    is_encrypted_token,
    key_fingerprint,
)
from shared.protocol import create_packet, decode_packets, encode_packet


def _sanitize_for_log(packet):
    """Build a compact, password-safe JSON preview for the Live Packet Inspector."""
    clean = {}
    for key, value in packet.items():
        if key == "password":
            clean[key] = "***"
        elif key == "file_data" and isinstance(value, str):
            clean[key] = f"<base64 {len(value)} chars>"
        elif key == "public_key" and isinstance(value, str):
            clean[key] = f"<{key_fingerprint(value)}>"
        elif key == "public_keys" and isinstance(value, dict):
            clean[key] = f"<{len(value)} keys>"
        elif key == "public_history" and isinstance(value, list):
            clean[key] = f"<{len(value)} messages>"
        elif key == "messages" and isinstance(value, list):
            clean[key] = f"<{len(value)} messages>"
        elif isinstance(value, str) and len(value) > 120:
            clean[key] = value[:117] + "..."
        else:
            clean[key] = value
    return json.dumps(clean, ensure_ascii=False)


class NetworkClient(QObject):
    # Signals marshaled from socket thread to Qt GUI thread
    login_success = Signal(dict)
    login_failed = Signal(str)
    public_message_received = Signal(dict)
    private_message_received = Signal(dict)
    room_message_received = Signal(dict)
    file_message_received = Signal(dict)
    typing_received = Signal(dict)
    history_received = Signal(dict)
    receipt_updated = Signal(dict)
    reaction_updated = Signal(dict)
    room_joined = Signal(dict)
    room_left = Signal(dict)
    room_notice_received = Signal(dict)
    room_list_received = Signal(list)
    join_notice_received = Signal(str)
    leave_notice_received = Signal(str)
    user_list_received = Signal(list)
    directory_updated = Signal(dict)
    admin_response_received = Signal(dict)
    kicked_or_banned = Signal(str)
    latency_updated = Signal(float)
    packet_logged = Signal(dict)
    error_received = Signal(str)
    disconnected = Signal()

    def __init__(self, key_store=None):
        super().__init__()
        self._state_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self.key_store = key_store if key_store is not None else LocalKeyStore()
        self.socket = None
        self.username = None
        self.is_admin = False
        self.connected = False
        self.is_authenticated = False
        self._conn_id = 0
        self.host = HOST
        self.port = PORT
        self.tls_enabled = TLS_ENABLED

        # E2EE state (private key stays strictly local)
        self.private_key = None
        self.public_key = None
        self.peer_public_keys = {}

        # Live network telemetry & packet log
        self.packets_sent = 0
        self.packets_received = 0
        self.bytes_sent = 0
        self.bytes_received = 0
        self.latency_ms = None
        self.connected_at = None
        self.packet_log = deque(maxlen=200)

    def _reset_stats(self):
        self.packets_sent = 0
        self.packets_received = 0
        self.bytes_sent = 0
        self.bytes_received = 0
        self.latency_ms = None
        self.connected_at = None
        self.packet_log.clear()

    def _record_packet_log(self, direction, packet, size_bytes):
        entry = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "direction": direction,
            "type": str(packet.get("type") or "unknown"),
            "bytes": int(size_bytes),
            "summary": _sanitize_for_log(packet),
        }
        with self._state_lock:
            self.packet_log.append(entry)
        self.packet_logged.emit(entry)

    def get_packet_log(self):
        with self._state_lock:
            return list(self.packet_log)

    def clear_packet_log(self):
        with self._state_lock:
            self.packet_log.clear()

    def get_network_stats(self):
        with self._state_lock:
            uptime = (
                max(0, int(time.time() - self.connected_at))
                if self.connected_at
                else 0
            )
            return {
                "host": self.host,
                "port": self.port,
                "tls": self.tls_enabled,
                "connected": self.connected,
                "latency_ms": self.latency_ms,
                "packets_sent": self.packets_sent,
                "packets_received": self.packets_received,
                "bytes_sent": self.bytes_sent,
                "bytes_received": self.bytes_received,
                "uptime_sec": uptime,
                "e2ee_fingerprint": key_fingerprint(self.public_key),
            }

    # --- E2EE Helpers ---
    def has_e2ee_with(self, peer):
        with self._state_lock:
            return bool(self.private_key and self.peer_public_keys.get(peer))

    def peer_fingerprint(self, peer):
        with self._state_lock:
            pub = self.peer_public_keys.get(peer)
        return key_fingerprint(pub) if pub else None

    def my_fingerprint(self):
        return key_fingerprint(self.public_key)

    def decrypt_dm_text(self, peer, text):
        if not is_encrypted_token(text):
            return text, False
        with self._state_lock:
            priv = self.private_key
            peer_pub = self.peer_public_keys.get(peer)
        if not priv or not peer_pub:
            return "[Encrypted message — peer public key unavailable]", True
        try:
            return decrypt_message(text, priv, peer_pub), True
        except ValueError:
            return "[Encrypted message — unable to verify key]", True

    def _close_current_socket(self):
        with self._state_lock:
            self._conn_id += 1
            old_sock = self.socket
            self.socket = None
            self.connected = False
            self.is_authenticated = False
            self.is_admin = False

        if old_sock:
            try:
                old_sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                old_sock.close()
            except OSError:
                pass

    def connect_to_server(
        self,
        username,
        password,
        mode="login",
        host=None,
        port=None,
        use_tls=None,
    ):
        """Open a fresh TCP/TLS connection, load local E2EE keypair, and authenticate."""
        self._close_current_socket()

        target_host = (host or HOST).strip() or HOST
        target_port = int(port) if port else PORT
        tls_flag = TLS_ENABLED if use_tls is None else bool(use_tls)

        priv_key, pub_key = self.key_store.get_or_create_keypair(username)

        with self._state_lock:
            self._conn_id += 1
            conn_id = self._conn_id
            self.username = username
            self.host = target_host
            self.port = target_port
            self.tls_enabled = tls_flag
            self.private_key = priv_key
            self.public_key = pub_key
            self.peer_public_keys = {}
            self._reset_stats()

        thread = threading.Thread(
            target=self._connect_and_receive,
            args=(
                conn_id,
                username,
                password,
                mode,
                target_host,
                target_port,
                tls_flag,
                pub_key,
            ),
            daemon=True,
        )
        thread.start()

    def _connect_and_receive(
        self, conn_id, username, password, mode, host, port, use_tls, pub_key
    ):
        sock = None
        auth_error_emitted = False
        authenticated_this_conn = False

        try:
            raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            raw_sock.settimeout(5.0)
            raw_sock.connect((host, port))

            if use_tls:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                sock = ctx.wrap_socket(raw_sock, server_hostname=host)
            else:
                sock = raw_sock

            sock.settimeout(None)

            with self._state_lock:
                if conn_id != self._conn_id:
                    sock.close()
                    return
                self.socket = sock
                self.connected = True
                self.connected_at = time.time()

            pkt_type = "register" if mode == "register" else "login"
            auth_pkt = create_packet(
                pkt_type,
                sender=username,
                extra={"password": password, "public_key": pub_key},
            )
            encoded_auth = encode_packet(auth_pkt)
            with self._send_lock:
                sock.sendall(encoded_auth)
            with self._state_lock:
                self.packets_sent += 1
                self.bytes_sent += len(encoded_auth)
            self._record_packet_log("TX", auth_pkt, len(encoded_auth))

            raw_buffer = b""
            while True:
                with self._state_lock:
                    if not self.connected or conn_id != self._conn_id:
                        break

                data = sock.recv(BUFFER_SIZE)
                if not data:
                    break

                with self._state_lock:
                    self.bytes_received += len(data)

                raw_buffer += data
                try:
                    packets, raw_buffer = decode_packets(raw_buffer)
                except ValueError as exc:
                    self.error_received.emit(str(exc))
                    break

                for pkt in packets:
                    with self._state_lock:
                        self.packets_received += 1
                    self._record_packet_log("RX", pkt, len(encode_packet(pkt)))

                    t = pkt.get("type")
                    if t == "login_success":
                        authenticated_this_conn = True
                        with self._state_lock:
                            self.is_authenticated = True
                            self.username = pkt.get("username") or self.username
                            self.is_admin = bool(pkt.get("is_admin", False))
                            self.tls_enabled = bool(pkt.get("tls", self.tls_enabled))
                            self.peer_public_keys.update(pkt.get("public_keys") or {})
                        self.login_success.emit(pkt)
                    elif t == "login_failed":
                        auth_error_emitted = True
                        self.login_failed.emit(pkt.get("message") or "Authentication failed.")
                        return
                    elif t == "public_message":
                        self.public_message_received.emit(pkt)
                    elif t == "private_message":
                        self.private_message_received.emit(pkt)
                    elif t == "room_message":
                        self.room_message_received.emit(pkt)
                    elif t == "file_message":
                        self.file_message_received.emit(pkt)
                    elif t == "typing":
                        self.typing_received.emit(pkt)
                    elif t == "history_response":
                        self.history_received.emit(pkt)
                    elif t == "receipt_update":
                        self.receipt_updated.emit(pkt)
                    elif t == "reaction_update":
                        self.reaction_updated.emit(pkt)
                    elif t == "room_joined":
                        self.room_joined.emit(pkt)
                    elif t == "room_left":
                        self.room_left.emit(pkt)
                    elif t == "room_notice":
                        self.room_notice_received.emit(pkt)
                    elif t == "room_list":
                        self.room_list_received.emit(pkt.get("rooms", []))
                    elif t == "join_notice":
                        self.join_notice_received.emit(pkt.get("message", ""))
                    elif t == "leave_notice":
                        self.leave_notice_received.emit(pkt.get("message", ""))
                    elif t == "user_list":
                        with self._state_lock:
                            self.peer_public_keys.update(pkt.get("public_keys") or {})
                        self.user_list_received.emit(pkt.get("users", []))
                        self.directory_updated.emit(pkt)
                    elif t == "admin_response":
                        self.admin_response_received.emit(pkt)
                    elif t == "pong":
                        sent_ts = pkt.get("client_ts")
                        if isinstance(sent_ts, (int, float)):
                            rtt = max(0.1, round((time.perf_counter() * 1000.0) - sent_ts, 1))
                            with self._state_lock:
                                self.latency_ms = rtt
                            self.latency_updated.emit(rtt)
                    elif t in ("kicked", "banned"):
                        self.kicked_or_banned.emit(pkt.get("message", "Disconnected by admin."))
                        return
                    elif t == "error":
                        if not authenticated_this_conn:
                            auth_error_emitted = True
                            self.login_failed.emit(pkt.get("message") or "Server error.")
                            return
                        self.error_received.emit(pkt.get("message") or "Server error.")

        except socket.timeout:
            with self._state_lock:
                still_active = conn_id == self._conn_id
            if still_active and not authenticated_this_conn:
                auth_error_emitted = True
                self.login_failed.emit(
                    f"Connection timed out ({host}:{port}). Ensure the VibeChat server is running."
                )
        except OSError as exc:
            with self._state_lock:
                still_active = conn_id == self._conn_id
            if still_active and not authenticated_this_conn:
                auth_error_emitted = True
                self.login_failed.emit(f"Could not connect to {host}:{port}: {exc}")
        finally:
            was_active = False
            was_authenticated = False
            with self._state_lock:
                if conn_id == self._conn_id:
                    was_active = True
                    was_authenticated = self.is_authenticated
                    self.connected = False
                    self.is_authenticated = False
                    self.is_admin = False
                    self.socket = None

            if sock:
                try:
                    sock.close()
                except OSError:
                    pass

            if was_active:
                if was_authenticated:
                    self.disconnected.emit()
                elif not auth_error_emitted:
                    self.login_failed.emit("Connection closed by server.")

    def send_packet(self, packet):
        with self._state_lock:
            sock = self.socket
            connected = self.connected

        if not connected or not sock:
            self.error_received.emit("Not connected to server.")
            return False

        encoded = encode_packet(packet)
        try:
            with self._send_lock:
                sock.sendall(encoded)
            with self._state_lock:
                self.packets_sent += 1
                self.bytes_sent += len(encoded)
            self._record_packet_log("TX", packet, len(encoded))
            return True
        except OSError as exc:
            self.error_received.emit(f"Failed to send message: {exc}")
            self._close_current_socket()
            self.disconnected.emit()
            return False

    def send_public(self, msg, reply_to=None):
        pkt = create_packet(
            "public_message",
            sender=self.username,
            message=msg,
            extra={"reply_to": reply_to},
        )
        return self.send_packet(pkt)

    def send_private(self, target, msg, reply_to=None):
        with self._state_lock:
            priv = self.private_key
            peer_pub = self.peer_public_keys.get(target)

        encrypted = False
        payload_msg = msg
        if priv and peer_pub:
            try:
                payload_msg = encrypt_message(msg, priv, peer_pub)
                encrypted = True
            except Exception:
                encrypted = False
                payload_msg = msg

        pkt = create_packet(
            "private_message",
            sender=self.username,
            target=target,
            message=payload_msg,
            extra={"encrypted": encrypted, "reply_to": reply_to},
        )
        return self.send_packet(pkt)

    def send_mark_read(self, peer):
        if not self.connected or not self.is_authenticated or not peer:
            return False
        pkt = create_packet("mark_read", sender=self.username, target=peer)
        return self.send_packet(pkt)

    def send_reaction(self, message_id, emoji):
        if not message_id or not emoji:
            return False
        pkt = create_packet(
            "react",
            sender=self.username,
            extra={"message_id": int(message_id), "emoji": emoji},
        )
        return self.send_packet(pkt)

    def send_file(self, chat_type, file_path, caption="", target=None, room=None):
        if not file_path or not os.path.isfile(file_path):
            self.error_received.emit("Selected file does not exist.")
            return False

        file_size = os.path.getsize(file_path)
        if file_size == 0:
            self.error_received.emit("Cannot share an empty file.")
            return False
        if file_size > MAX_FILE_SIZE_BYTES:
            max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
            self.error_received.emit(f"File exceeds the {max_mb} MB size limit.")
            return False

        try:
            with open(file_path, "rb") as handle:
                encoded_b64 = base64.b64encode(handle.read()).decode("ascii")
        except OSError as exc:
            self.error_received.emit(f"Could not read file: {exc}")
            return False

        pkt = create_packet(
            "file_message",
            sender=self.username,
            target=target,
            room=room,
            message=caption,
            extra={
                "chat_type": chat_type,
                "filename": os.path.basename(file_path),
                "file_size": file_size,
                "file_data": encoded_b64,
            },
        )
        return self.send_packet(pkt)

    def send_typing(self, chat_type, is_typing, target=None, room=None):
        if not self.connected or not self.is_authenticated:
            return False
        pkt = create_packet(
            "typing",
            sender=self.username,
            target=target,
            room=room,
            extra={"chat_type": chat_type, "is_typing": bool(is_typing)},
        )
        return self.send_packet(pkt)

    def request_history(self, chat_type, room=None, target=None):
        if not self.connected or not self.is_authenticated:
            return False
        pkt = create_packet(
            "get_history",
            sender=self.username,
            room=room,
            target=target,
            extra={"chat_type": chat_type},
        )
        return self.send_packet(pkt)

    def send_ping(self):
        if not self.connected or not self.is_authenticated:
            return False
        pkt = create_packet(
            "ping",
            sender=self.username,
            extra={"client_ts": time.perf_counter() * 1000.0},
        )
        return self.send_packet(pkt)

    def join_room(self, room_name):
        pkt = create_packet("join_room", sender=self.username, room=room_name)
        return self.send_packet(pkt)

    def leave_room(self, room_name):
        pkt = create_packet("leave_room", sender=self.username, room=room_name)
        return self.send_packet(pkt)

    def send_room_message(self, room_name, msg, reply_to=None):
        pkt = create_packet(
            "room_message",
            sender=self.username,
            room=room_name,
            message=msg,
            extra={"reply_to": reply_to},
        )
        return self.send_packet(pkt)

    def send_kick(self, target):
        pkt = create_packet("kick", sender=self.username, target=target)
        return self.send_packet(pkt)

    def send_ban(self, target, reason="No reason provided"):
        pkt = create_packet("ban", sender=self.username, target=target, message=reason)
        return self.send_packet(pkt)

    def send_unban(self, target):
        pkt = create_packet("unban", sender=self.username, target=target)
        return self.send_packet(pkt)

    def logout(self):
        with self._state_lock:
            sock = self.socket
            connected = self.connected
            was_authenticated = self.is_authenticated

        if connected and sock:
            pkt = create_packet("logout", sender=self.username)
            encoded = encode_packet(pkt)
            try:
                with self._send_lock:
                    sock.sendall(encoded)
            except OSError:
                pass

        self._close_current_socket()
        if was_authenticated:
            self.disconnected.emit()
