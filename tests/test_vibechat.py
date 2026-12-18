# tests/test_vibechat.py

import base64
import os
import socket
import tempfile
import threading
import time
import unittest

from server.database import Database, hash_password, verify_password
from server.server_main import ChatServer
from shared.config import MAX_BUFFER_SIZE
from shared.discovery import discover_lan_servers
from shared.e2ee import (
    LocalKeyStore,
    decrypt_message,
    encrypt_message,
    generate_keypair,
    is_encrypted_token,
    key_fingerprint,
)
from shared.protocol import create_packet, decode_packets, encode_packet


class TestProtocol(unittest.TestCase):
    def test_encode_decode_split_multibyte_utf8(self):
        pkt = create_packet("public_message", sender="alice", message="Hello 👋 বাংলা 🚀")
        encoded = encode_packet(pkt)

        # Split right inside a multi-byte UTF-8 character
        split_at = encoded.index("👋".encode("utf-8")) + 2
        part1, part2 = encoded[:split_at], encoded[split_at:]

        packets1, rem1 = decode_packets(part1)
        self.assertEqual(packets1, [])

        packets2, rem2 = decode_packets(rem1 + part2)
        self.assertEqual(len(packets2), 1)
        self.assertEqual(packets2[0]["message"], "Hello 👋 বাংলা 🚀")
        self.assertEqual(rem2, b"")

    def test_buffer_limit_enforced(self):
        oversized = b"x" * (MAX_BUFFER_SIZE + 1)
        with self.assertRaises(ValueError):
            decode_packets(oversized)

    def test_extra_cannot_override_core_type(self):
        pkt = create_packet("login", sender="alice", extra={"type": "admin", "password": "secret"})
        self.assertEqual(pkt["type"], "login")
        self.assertEqual(pkt["password"], "secret")


class TestE2EE(unittest.TestCase):
    def test_dh_encrypt_decrypt_and_tamper_detection(self):
        a_priv, a_pub = generate_keypair()
        b_priv, b_pub = generate_keypair()

        plaintext = "Top secret E2EE message 🔐 বাংলা"
        token = encrypt_message(plaintext, a_priv, b_pub)
        self.assertTrue(is_encrypted_token(token))
        self.assertNotIn("Top secret", token)

        # Recipient decrypts with their private key + sender's public key
        self.assertEqual(decrypt_message(token, b_priv, a_pub), plaintext)
        # Sender can also decrypt their own history with their private key + peer's public key
        self.assertEqual(decrypt_message(token, a_priv, b_pub), plaintext)

        # Tampering with ciphertext must fail HMAC verification
        parts = token.split("$")
        flipped = ("00" if parts[3][:2] != "00" else "ff") + parts[3][2:]
        tampered = "$".join([parts[0], parts[1], parts[2], flipped, parts[4]])
        with self.assertRaises(ValueError):
            decrypt_message(tampered, b_priv, a_pub)

        self.assertEqual(len(key_fingerprint(a_pub)), 19)  # XXXX:XXXX:XXXX:XXXX


class TestDatabaseSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db = Database(backend="sqlite", sqlite_path=self.tmp.name)

    def tearDown(self):
        self.db.close()
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_scrypt_hashing_and_verification(self):
        hashed = hash_password("s3cr3t!")
        self.assertTrue(hashed.startswith("scrypt$"))
        valid, needs_upgrade = verify_password(hashed, "s3cr3t!")
        self.assertTrue(valid)
        self.assertFalse(needs_upgrade)

        invalid, _ = verify_password(hashed, "wrong")
        self.assertFalse(invalid)

    def test_legacy_plaintext_auto_upgrade(self):
        # Insert a legacy plaintext password directly
        self.db._execute(
            "INSERT INTO users (username, password, is_admin) VALUES (?, ?, ?)",
            ("legacy_user", "oldpass", 0),
        )
        self.assertTrue(self.db.verify_login("legacy_user", "oldpass"))
        upgraded_row = self.db.get_user("legacy_user")
        self.assertTrue(upgraded_row["password"].startswith("scrypt$"))
        self.assertTrue(self.db.verify_login("legacy_user", "oldpass"))

    def test_admin_and_ban_persistence(self):
        self.assertTrue(self.db.register_user("admin", "adminpass"))
        self.assertTrue(self.db.register_user("bob", "bobpass"))
        self.assertTrue(self.db.is_admin("admin"))
        self.assertFalse(self.db.is_admin("bob"))

        self.assertFalse(self.db.is_user_banned("bob"))
        self.assertTrue(self.db.ban_user("bob", "admin", "Spamming"))
        self.assertTrue(self.db.is_user_banned("bob"))
        self.assertEqual(self.db.get_ban_info("bob")["reason"], "Spamming")

        self.assertTrue(self.db.unban_user("bob"))
        self.assertFalse(self.db.is_user_banned("bob"))


class SocketTestClient:
    def __init__(self, host, port):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(3.0)
        self.sock.connect((host, port))
        self.buf = b""
        self.queue = []

    def send(self, packet):
        self.sock.sendall(encode_packet(packet))

    def recv_packet(self, expected_type=None, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.queue:
                pkt = self.queue.pop(0)
                if expected_type is None or pkt.get("type") == expected_type:
                    return pkt
                continue
            try:
                data = self.sock.recv(4096)
                if not data:
                    return None
                self.buf += data
                packets, self.buf = decode_packets(self.buf)
                self.queue.extend(packets)
            except socket.timeout:
                continue
        return None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class TestServerIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db = Database(backend="sqlite", sqlite_path=self.tmp.name)
        self.server = ChatServer(
            host="127.0.0.1",
            port=0,
            database=self.db,
            enable_discovery=False,
        )
        self.thread = threading.Thread(target=self.server.start, daemon=True)
        self.thread.start()

        deadline = time.time() + 3.0
        while not self.server.is_running and time.time() < deadline:
            time.sleep(0.02)
        self.assertTrue(self.server.is_running)

    def tearDown(self):
        self.server.stop()
        self.thread.join(timeout=2.0)
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_register_login_self_in_user_list_and_messaging(self):
        c1 = SocketTestClient("127.0.0.1", self.server.port)
        c2 = SocketTestClient("127.0.0.1", self.server.port)
        try:
            # Register alice -> must include 'alice' in login_success users
            c1.send(create_packet("register", sender="alice", extra={"password": "password1"}))
            pkt1 = c1.recv_packet("login_success")
            self.assertIsNotNone(pkt1)
            self.assertIn("alice", pkt1["users"])
            self.assertIn("General", pkt1["rooms"])

            # Wrong password returns login_failed (not generic error)
            c_bad = SocketTestClient("127.0.0.1", self.server.port)
            c_bad.send(create_packet("login", sender="alice", extra={"password": "wrong"}))
            fail_pkt = c_bad.recv_packet("login_failed")
            self.assertIsNotNone(fail_pkt)
            self.assertIn("Incorrect password", fail_pkt["message"])
            c_bad.close()

            # Register bob -> includes both alice and bob
            c2.send(create_packet("register", sender="bob", extra={"password": "password2"}))
            pkt2 = c2.recv_packet("login_success")
            self.assertIsNotNone(pkt2)
            self.assertEqual(sorted(pkt2["users"]), ["alice", "bob"])

            # Public message delivered to both with timestamp
            c1.send(create_packet("public_message", sender="alice", message="Hello everyone!"))
            pub1 = c1.recv_packet("public_message")
            pub2 = c2.recv_packet("public_message")
            self.assertEqual(pub1["message"], "Hello everyone!")
            self.assertEqual(pub2["sender"], "alice")

            # Private message delivered to target and echoed to sender
            c1.send(create_packet("private_message", sender="alice", target="bob", message="Secret hi"))
            pm_bob = c2.recv_packet("private_message")
            pm_alice = c1.recv_packet("private_message")
            self.assertEqual(pm_bob["message"], "Secret hi")
            self.assertEqual(pm_alice["target"], "bob")

            # Rooms: join & room_message
            c1.send(create_packet("join_room", sender="alice", room="Dev"))
            self.assertIsNotNone(c1.recv_packet("room_joined"))
            c2.send(create_packet("join_room", sender="bob", room="Dev"))
            self.assertIsNotNone(c2.recv_packet("room_joined"))

            c1.send(create_packet("room_message", sender="alice", room="Dev", message="Room ping"))
            rm_bob = c2.recv_packet("room_message")
            self.assertEqual(rm_bob["room"], "Dev")
            self.assertEqual(rm_bob["message"], "Room ping")
        finally:
            c1.close()
            c2.close()

    def test_admin_kick_and_ban(self):
        c_admin = SocketTestClient("127.0.0.1", self.server.port)
        c_user = SocketTestClient("127.0.0.1", self.server.port)
        try:
            c_admin.send(create_packet("register", sender="admin", extra={"password": "adminpass"}))
            admin_login = c_admin.recv_packet("login_success")
            self.assertTrue(admin_login["is_admin"])

            c_user.send(create_packet("register", sender="charlie", extra={"password": "charliepass"}))
            user_login = c_user.recv_packet("login_success")
            self.assertFalse(user_login["is_admin"])

            # Non-admin cannot kick
            c_user.send(create_packet("kick", sender="charlie", target="admin"))
            denied = c_user.recv_packet("admin_response")
            self.assertFalse(denied["ok"])

            # Admin bans charlie
            c_admin.send(create_packet("ban", sender="admin", target="charlie", message="Rule violation"))
            ban_resp = c_admin.recv_packet("admin_response")
            self.assertTrue(ban_resp["ok"])

            banned_notice = c_user.recv_packet("banned")
            self.assertIsNotNone(banned_notice)
            self.assertIn("Rule violation", banned_notice["message"])

            # Banned user cannot log back in
            c_retry = SocketTestClient("127.0.0.1", self.server.port)
            c_retry.send(create_packet("login", sender="charlie", extra={"password": "charliepass"}))
            retry_fail = c_retry.recv_packet("login_failed")
            self.assertIsNotNone(retry_fail)
            self.assertIn("banned", retry_fail["message"].lower())
            c_retry.close()
        finally:
            c_admin.close()
            c_user.close()

    def test_network_client_logout_does_not_emit_login_failed(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from client.network_client import NetworkClient

        app = QApplication.instance() or QApplication([])
        net = NetworkClient(key_store=LocalKeyStore(tempfile.mkdtemp()))
        events = {"success": [], "failed": [], "disconnected": []}
        net.login_success.connect(lambda p: events["success"].append(p))
        net.login_failed.connect(lambda m: events["failed"].append(m))
        net.disconnected.connect(lambda: events["disconnected"].append(True))

        net.connect_to_server(
            "mahin", "pass1234", mode="register", host="127.0.0.1", port=self.server.port
        )
        deadline = time.time() + 3.0
        while not events["success"] and time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)
        self.assertEqual(len(events["success"]), 1)

        net.logout()
        time.sleep(0.15)
        app.processEvents()
        self.assertEqual(events["failed"], [])
        self.assertEqual(len(events["disconnected"]), 1)

    def test_persistent_history_file_transfer_typing_and_ping(self):
        c1 = SocketTestClient("127.0.0.1", self.server.port)
        c2 = SocketTestClient("127.0.0.1", self.server.port)
        try:
            c1.send(create_packet("register", sender="alice", extra={"password": "password1"}))
            self.assertIsNotNone(c1.recv_packet("login_success"))
            c2.send(create_packet("register", sender="bob", extra={"password": "password2"}))
            self.assertIsNotNone(c2.recv_packet("login_success"))

            # Public + Private messages saved to DB
            c1.send(create_packet("public_message", sender="alice", message="Persisted hello"))
            self.assertIsNotNone(c2.recv_packet("public_message"))
            c1.send(create_packet("private_message", sender="alice", target="bob", message="DM saved"))
            self.assertIsNotNone(c2.recv_packet("private_message"))

            # Typing indicator routed to recipient
            c1.send(
                create_packet(
                    "typing",
                    sender="alice",
                    target="bob",
                    extra={"chat_type": "private", "is_typing": True},
                )
            )
            typing_pkt = c2.recv_packet("typing")
            self.assertIsNotNone(typing_pkt)
            self.assertEqual(typing_pkt["sender"], "alice")
            self.assertTrue(typing_pkt["is_typing"])

            # Binary file transfer over TCP
            payload_bytes = b"VibeChat TCP binary attachment test!\n"
            b64_payload = base64.b64encode(payload_bytes).decode("ascii")
            c1.send(
                create_packet(
                    "file_message",
                    sender="alice",
                    target="bob",
                    message="Check this report",
                    extra={
                        "chat_type": "private",
                        "filename": "report.txt",
                        "file_size": len(payload_bytes),
                        "file_data": b64_payload,
                    },
                )
            )
            file_pkt = c2.recv_packet("file_message")
            self.assertIsNotNone(file_pkt)
            self.assertEqual(file_pkt["filename"], "report.txt")
            self.assertEqual(base64.b64decode(file_pkt["file_data"]), payload_bytes)

            # Heartbeat ping / pong telemetry
            c1.send(create_packet("ping", sender="alice", extra={"client_ts": 12345.0}))
            pong = c1.recv_packet("pong")
            self.assertIsNotNone(pong)
            self.assertEqual(pong["client_ts"], 12345.0)
            self.assertEqual(pong["online_count"], 2)

            # Private history query returns saved DM and attachment metadata
            c2.send(
                create_packet(
                    "get_history",
                    sender="bob",
                    target="alice",
                    extra={"chat_type": "private"},
                )
            )
            hist_pkt = c2.recv_packet("history_response")
            self.assertIsNotNone(hist_pkt)
            contents = [m["content"] for m in hist_pkt["messages"]]
            self.assertIn("DM saved", contents)
            self.assertIn("Check this report", contents)

            # Reconnect receives public_history automatically
            c1.close()
            time.sleep(0.05)
            c1_re = SocketTestClient("127.0.0.1", self.server.port)
            c1_re.send(create_packet("login", sender="alice", extra={"password": "password1"}))
            re_login = c1_re.recv_packet("login_success")
            self.assertIsNotNone(re_login)
            pub_contents = [m["content"] for m in re_login.get("public_history", [])]
            self.assertIn("Persisted hello", pub_contents)
            c1_re.close()
        finally:
            c1.close()
            c2.close()

    def test_e2ee_offline_dm_receipts_replies_and_reactions(self):
        a_priv, a_pub = generate_keypair()
        b_priv, b_pub = generate_keypair()

        c1 = SocketTestClient("127.0.0.1", self.server.port)
        c2 = SocketTestClient("127.0.0.1", self.server.port)
        try:
            c1.send(
                create_packet(
                    "register",
                    sender="alice",
                    extra={"password": "password1", "public_key": a_pub},
                )
            )
            self.assertIsNotNone(c1.recv_packet("login_success"))

            c2.send(
                create_packet(
                    "register",
                    sender="bob",
                    extra={"password": "password2", "public_key": b_pub},
                )
            )
            self.assertIsNotNone(c2.recv_packet("login_success"))

            # Bob disconnects -> offline
            c2.close()
            time.sleep(0.08)

            # Alice sends an E2EE offline DM with a reply quote to offline Bob
            cipher = encrypt_message("Offline E2EE secret!", a_priv, b_pub)
            c1.send(
                create_packet(
                    "private_message",
                    sender="alice",
                    target="bob",
                    message=cipher,
                    extra={
                        "encrypted": True,
                        "reply_to": {"id": None, "sender": "bob", "preview": "Earlier note"},
                    },
                )
            )
            echo = c1.recv_packet("private_message")
            self.assertIsNotNone(echo)
            self.assertEqual(echo["status"], "sent")
            self.assertTrue(echo["encrypted"])
            msg_id = echo["message_id"]

            # Database must only store ciphertext, never plaintext!
            stored = self.db.get_message_by_id(msg_id)
            self.assertTrue(is_encrypted_token(stored["content"]))
            self.assertNotIn("Offline E2EE secret!", stored["content"])

            # Bob reconnects -> server marks DM delivered, sends unread count & receipt_update
            c2_re = SocketTestClient("127.0.0.1", self.server.port)
            c2_re.send(
                create_packet(
                    "login",
                    sender="bob",
                    extra={"password": "password2", "public_key": b_pub},
                )
            )
            bob_login = c2_re.recv_packet("login_success")
            self.assertIsNotNone(bob_login)
            self.assertEqual(bob_login["unread_dms"].get("alice"), 1)

            delivered_rcpt = c1.recv_packet("receipt_update")
            self.assertIsNotNone(delivered_rcpt)
            self.assertEqual(delivered_rcpt["status"], "delivered")
            self.assertIn(msg_id, delivered_rcpt["message_ids"])

            # Bob loads DM history, decrypts ciphertext, and marks read
            c2_re.send(
                create_packet(
                    "get_history",
                    sender="bob",
                    target="alice",
                    extra={"chat_type": "private"},
                )
            )
            hist = c2_re.recv_packet("history_response")
            self.assertEqual(len(hist["messages"]), 1)
            self.assertEqual(
                decrypt_message(hist["messages"][0]["content"], b_priv, a_pub),
                "Offline E2EE secret!",
            )
            self.assertEqual(hist["messages"][0]["reply_to"]["preview"], "Earlier note")

            c2_re.send(create_packet("mark_read", sender="bob", target="alice"))
            read_rcpt = c1.recv_packet("receipt_update")
            self.assertIsNotNone(read_rcpt)
            self.assertEqual(read_rcpt["status"], "read")
            self.assertIn(msg_id, read_rcpt["message_ids"])

            # Bob reacts with 🔥 -> both clients receive reaction_update
            c2_re.send(
                create_packet("react", sender="bob", extra={"message_id": msg_id, "emoji": "🔥"})
            )
            react_a = c1.recv_packet("reaction_update")
            react_b = c2_re.recv_packet("reaction_update")
            self.assertEqual(react_a["reactions"], {"🔥": ["bob"]})
            self.assertEqual(react_b["reactions"], {"🔥": ["bob"]})
            c2_re.close()
        finally:
            c1.close()
            c2.close()

    def test_udp_lan_auto_discovery(self):
        tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp_db.close()
        db = Database(backend="sqlite", sqlite_path=tmp_db.name)
        disc_port = 55123
        srv = ChatServer(
            host="127.0.0.1",
            port=0,
            database=db,
            enable_discovery=True,
            discovery_port=disc_port,
        )
        t = threading.Thread(target=srv.start, daemon=True)
        t.start()
        try:
            deadline = time.time() + 3.0
            while not srv.is_running and time.time() < deadline:
                time.sleep(0.02)
            servers = discover_lan_servers(timeout=0.8, discovery_port=disc_port)
            self.assertTrue(any(s["port"] == srv.port for s in servers))
        finally:
            srv.stop()
            t.join(timeout=2.0)
            if os.path.exists(tmp_db.name):
                os.remove(tmp_db.name)


class TestUISmoke(unittest.TestCase):
    def test_windows_instantiate_and_switch_modes(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from client.client_main import load_stylesheet
        from client.network_client import NetworkClient
        from client.ui.chat_window import ChatWindow
        from client.ui.login_window import LoginWindow
        from client.ui.splash_screen import SplashScreen

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(load_stylesheet("light"))
        self.assertTrue(len(load_stylesheet("dark")) > 100)

        net = NetworkClient(key_store=LocalKeyStore(tempfile.mkdtemp()))
        splash = SplashScreen(duration_ms=50)
        login = LoginWindow(net)
        login.set_auth_mode("register")
        self.assertEqual(login.auth_mode, "register")
        login.show_error("Sample error")
        login.reset_form()
        self.assertTrue(login.login_button.isEnabled())

        chat = ChatWindow(
            net,
            username="alice",
            initial_users=["alice", "bob"],
            initial_offline_users=["charlie"],
            initial_rooms=["General", "Dev"],
            is_admin=True,
            initial_unread_dms={"charlie": 2},
        )
        self.assertEqual(chat.unread_counts.get(("private", "charlie")), 2)
        chat.on_public_message(
            {
                "message_id": 10,
                "sender": "bob",
                "message": "Hi!",
                "timestamp": "12:00",
                "reply_to": {"id": 1, "sender": "alice", "preview": "Welcome"},
                "reactions": {"👍": ["alice"]},
            }
        )
        chat.on_file_message(
            {
                "message_id": 11,
                "chat_type": "public",
                "sender": "bob",
                "message": "Attached notes",
                "filename": "notes.txt",
                "file_size": 12,
                "file_data": base64.b64encode(b"hello world!").decode("ascii"),
                "timestamp": "12:00",
            }
        )
        chat.on_typing_received({"chat_type": "public", "sender": "bob", "is_typing": True})
        self.assertIn("bob", chat.typing_label.text())
        chat._on_search_changed("notes")
        chat._on_search_changed("")
        chat.on_latency_updated(2.4)
        self.assertIn("2 ms", chat.status_chip.text())
        chat.show_network_inspector(tab_index=1)
        self.assertIsNotNone(chat._inspector_dialog)
        chat.toggle_theme()
        chat.toggle_theme()

        chat.on_private_message({"sender": "bob", "target": "alice", "message": "DM!", "timestamp": "12:01"})
        self.assertEqual(chat.unread_counts.get(("private", "bob")), 1)
        chat._switch_conversation("private", "bob")
        self.assertNotIn(("private", "bob"), chat.unread_counts)

        chat.cleanup_and_close()
        login.close()
        splash.close()


if __name__ == "__main__":
    unittest.main()
