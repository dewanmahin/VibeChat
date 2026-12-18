# server/server_main.py

import base64
import os
import re
import socket
import ssl
import threading

from shared.config import (
    BUFFER_SIZE,
    DEFAULT_ROOM,
    DISCOVERY_PORT,
    HISTORY_LIMIT,
    HOST,
    MAX_FILE_SIZE_BYTES,
    MAX_LOGIN_ATTEMPTS,
    MAX_MESSAGE_LENGTH,
    MAX_USERNAME_LENGTH,
    MIN_PASSWORD_LENGTH,
    MIN_USERNAME_LENGTH,
    PORT,
    TLS_CERT_FILE,
    TLS_ENABLED,
    TLS_KEY_FILE,
)
from shared.discovery import DiscoveryServer
from shared.protocol import create_packet, decode_packets, encode_packet
from server.admin_manager import AdminManager
from server.database import Database
from server.room_manager import RoomManager

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
RESERVED_USERNAMES = {"server", "system", "you", "public", "all"}


class ChatServer:
    def __init__(
        self,
        host=HOST,
        port=PORT,
        database=None,
        tls_enabled=None,
        tls_cert=None,
        tls_key=None,
        enable_discovery=True,
        discovery_port=DISCOVERY_PORT,
    ):
        self.host = host
        self.port = port
        self.server_socket = None
        self.is_running = False
        self.enable_discovery = enable_discovery
        self.discovery_port = discovery_port
        self.discovery_server = None

        self.clients = {}
        self.client_usernames = {}
        self.socket_locks = {}

        self.lock = threading.Lock()
        self.database = database if database is not None else Database()
        self.room_manager = RoomManager()
        self.admin_manager = AdminManager(self, self.database)

        # Optional TLS setup
        self.tls_enabled = TLS_ENABLED if tls_enabled is None else bool(tls_enabled)
        self.ssl_context = None
        if self.tls_enabled:
            cert_path = tls_cert or TLS_CERT_FILE
            key_path = tls_key or TLS_KEY_FILE
            if not cert_path or not key_path:
                raise RuntimeError(
                    "TLS is enabled (VIBECHAT_TLS=1), but VIBECHAT_TLS_CERT / VIBECHAT_TLS_KEY are not set."
                )
            self.ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.ssl_context.load_cert_chain(certfile=cert_path, keyfile=key_path)

    def start(self):
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.settimeout(1.0)

        try:
            self.server_socket.bind((self.host, self.port))
            self.port = self.server_socket.getsockname()[1]
            self.server_socket.listen(20)
            self.is_running = True
            mode = "TLS" if self.tls_enabled else "TCP"
            print(
                f"[SERVER STARTED] VibeChat listening on {self.host}:{self.port} "
                f"({mode}, DB: {self.database.backend})"
            )
        except Exception as exc:
            print(f"[BIND ERROR] Could not start server: {exc}")
            self.stop()
            return

        if self.enable_discovery:
            self.discovery_server = DiscoveryServer(
                tcp_host=self.host,
                tcp_port=self.port,
                tls_enabled=self.tls_enabled,
                discovery_port=self.discovery_port,
            )
            self.discovery_server.start()

        try:
            while self.is_running:
                try:
                    raw_socket, client_address = self.server_socket.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break

                if self.ssl_context is not None:
                    try:
                        client_socket = self.ssl_context.wrap_socket(
                            raw_socket, server_side=True
                        )
                    except ssl.SSLError as exc:
                        print(f"[TLS ERROR] Handshake failed for {client_address}: {exc}")
                        raw_socket.close()
                        continue
                else:
                    client_socket = raw_socket

                print(f"[NEW CONNECTION] {client_address}")
                with self.lock:
                    self.socket_locks[client_socket] = threading.Lock()

                thread = threading.Thread(
                    target=self.handle_client,
                    args=(client_socket, client_address),
                    daemon=True,
                )
                thread.start()
        except KeyboardInterrupt:
            print("\n[SERVER] Shutting down on keyboard interrupt...")
        finally:
            self.stop()

    def stop(self):
        with self.lock:
            if not self.is_running and self.server_socket is None:
                return
            self.is_running = False
            sockets_to_close = list(self.socket_locks.keys())
            self.clients.clear()
            self.client_usernames.clear()
            self.socket_locks.clear()
            server_sock = self.server_socket
            self.server_socket = None
            disc = self.discovery_server
            self.discovery_server = None

        if disc:
            disc.stop()

        for sock in sockets_to_close:
            try:
                sock.close()
            except OSError:
                pass

        if server_sock:
            try:
                server_sock.close()
            except OSError:
                pass

        self.database.close()
        print("[SERVER CLOSED]")

    def get_client_socket(self, username):
        with self.lock:
            return self.clients.get(username)

    def send_packet(self, client_socket, packet):
        with self.lock:
            sock_lock = self.socket_locks.get(client_socket)

        encoded = encode_packet(packet)
        try:
            if sock_lock:
                with sock_lock:
                    client_socket.sendall(encoded)
            else:
                client_socket.sendall(encoded)
            return True
        except OSError:
            return False

    def send_error(self, client_socket, message):
        pkt = create_packet("error", sender="server", message=message)
        self.send_packet(client_socket, pkt)

    def send_login_failed(self, client_socket, message):
        pkt = create_packet("login_failed", sender="server", message=message)
        self.send_packet(client_socket, pkt)

    @staticmethod
    def _validate_username(username):
        if not isinstance(username, str):
            return False, "Username must be a string."
        cleaned = username.strip()
        if len(cleaned) < MIN_USERNAME_LENGTH or len(cleaned) > MAX_USERNAME_LENGTH:
            return (
                False,
                f"Username must be {MIN_USERNAME_LENGTH}-{MAX_USERNAME_LENGTH} characters long.",
            )
        if not USERNAME_PATTERN.match(cleaned):
            return (
                False,
                "Username may only contain letters, numbers, underscores, and hyphens.",
            )
        if cleaned.lower() in RESERVED_USERNAMES:
            return False, f"Username '{cleaned}' is reserved."
        return True, cleaned

    @staticmethod
    def _validate_password(password):
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            return (
                False,
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
            )
        return True, password

    @staticmethod
    def _sanitize_reply(reply_to):
        if not isinstance(reply_to, dict):
            return None
        preview = str(reply_to.get("preview") or "").strip()[:200]
        sender = str(reply_to.get("sender") or "").strip()[:64]
        if not preview and not sender:
            return None
        return {
            "id": reply_to.get("id"),
            "sender": sender,
            "preview": preview,
        }

    def _build_directory_snapshot(self):
        with self.lock:
            online_set = set(self.clients.keys())
            online_users = sorted(online_set)

        all_rows = self.database.get_all_users_with_keys()
        offline_users = []
        public_keys = {}
        for row in all_rows:
            uname = row["username"]
            if row.get("public_key"):
                public_keys[uname] = row["public_key"]
            if uname not in online_set:
                offline_users.append(uname)

        return online_users, sorted(offline_users), public_keys

    def _complete_login(self, client_socket, user, public_key=None):
        if public_key and isinstance(public_key, str):
            self.database.set_public_key(user, public_key.strip())

        with self.lock:
            if user in self.clients:
                self.send_login_failed(client_socket, "This account is already online.")
                return None

            self.clients[user] = client_socket
            self.client_usernames[client_socket] = user
            self.room_manager.add_user_to_room(user, DEFAULT_ROOM)

        online_users, offline_users, public_keys = self._build_directory_snapshot()
        rooms = self.room_manager.get_all_rooms()
        is_admin = self.database.is_admin(user)
        public_history = self.database.get_message_history("public", limit=HISTORY_LIMIT)

        # Mark any offline DMs waiting for `user` as delivered, and notify online senders
        delivered_by_sender = self.database.mark_dm_delivered(user)
        unread_dms = self.database.get_unread_dm_counts(user)

        print(f"[LOGIN] {user} is now online.")
        success_packet = create_packet(
            "login_success",
            sender="server",
            message=f"Welcome to VibeChat, {user}!",
            extra={
                "username": user,
                "users": online_users,
                "offline_users": offline_users,
                "public_keys": public_keys,
                "rooms": rooms,
                "is_admin": is_admin,
                "tls": self.tls_enabled,
                "public_history": public_history,
                "unread_dms": unread_dms,
            },
        )
        if not self.send_packet(client_socket, success_packet):
            self.remove_client(client_socket)
            return None

        # Notify online senders that their queued offline DMs are now delivered
        for orig_sender, msg_ids in delivered_by_sender.items():
            sender_sock = self.get_client_socket(orig_sender)
            if sender_sock:
                self.send_packet(
                    sender_sock,
                    create_packet(
                        "receipt_update",
                        sender="server",
                        extra={
                            "peer": user,
                            "status": "delivered",
                            "message_ids": msg_ids,
                        },
                    ),
                )

        self.broadcast(
            create_packet("join_notice", sender="server", message=f"{user} joined the chat."),
            exclude_socket=client_socket,
        )
        self.send_user_list(exclude_socket=client_socket)
        return user

    def handle_client(self, client_socket, client_address):
        username = None
        raw_buffer = b""
        failed_auth_attempts = 0

        try:
            while self.is_running:
                data = client_socket.recv(BUFFER_SIZE)
                if not data:
                    break

                raw_buffer += data
                try:
                    packets, raw_buffer = decode_packets(raw_buffer)
                except ValueError as exc:
                    self.send_error(client_socket, str(exc))
                    break

                for packet in packets:
                    p_type = packet.get("type")

                    # --- 1. REGISTER ---
                    if p_type == "register":
                        if username:
                            self.send_error(client_socket, "Already logged in.")
                            continue

                        ok_user, user_or_err = self._validate_username(packet.get("sender", ""))
                        if not ok_user:
                            self.send_login_failed(client_socket, user_or_err)
                            continue

                        ok_pw, pw_or_err = self._validate_password(packet.get("password"))
                        if not ok_pw:
                            self.send_login_failed(client_socket, pw_or_err)
                            continue

                        user, pw = user_or_err, pw_or_err
                        if self.database.get_user(user):
                            self.send_login_failed(
                                client_socket,
                                f"Username '{user}' is already taken. Try signing in instead.",
                            )
                            continue

                        pub_key = packet.get("public_key")
                        print(f"[DATABASE] Registering new user: {user}")
                        if not self.database.register_user(user, pw, public_key=pub_key):
                            self.send_login_failed(
                                client_socket,
                                "Registration failed. Please try again.",
                            )
                            continue

                        username = self._complete_login(client_socket, user, public_key=pub_key)

                    # --- 2. LOGIN ---
                    elif p_type == "login":
                        if username:
                            self.send_error(client_socket, "Already logged in.")
                            continue

                        user = str(packet.get("sender") or "").strip()
                        pw = packet.get("password")
                        if not user or not isinstance(pw, str) or not pw:
                            self.send_login_failed(
                                client_socket, "Please enter both username and password."
                            )
                            continue

                        ban_info = self.database.get_ban_info(user)
                        if ban_info:
                            reason = ban_info.get("reason", "No reason provided")
                            self.send_login_failed(
                                client_socket,
                                f"Your account has been banned. Reason: {reason}",
                            )
                            continue

                        if not self.database.get_user(user):
                            failed_auth_attempts += 1
                            if failed_auth_attempts >= MAX_LOGIN_ATTEMPTS:
                                self.send_login_failed(
                                    client_socket,
                                    "Too many failed attempts. Please try again later.",
                                )
                                return
                            self.send_login_failed(
                                client_socket,
                                "Account not found. Switch to Create Account to register.",
                            )
                            continue

                        if self.database.verify_login(user, pw):
                            username = self._complete_login(
                                client_socket,
                                user,
                                public_key=packet.get("public_key"),
                            )
                        else:
                            failed_auth_attempts += 1
                            if failed_auth_attempts >= MAX_LOGIN_ATTEMPTS:
                                self.send_login_failed(
                                    client_socket,
                                    "Too many failed login attempts. Disconnecting.",
                                )
                                return
                            self.send_login_failed(client_socket, "Incorrect password.")

                    # --- 3. PUBLISH PUBLIC KEY ---
                    elif p_type == "publish_key":
                        if not username:
                            continue
                        pub_key = packet.get("public_key")
                        if isinstance(pub_key, str) and pub_key.strip():
                            self.database.set_public_key(username, pub_key.strip())
                            self.send_user_list()

                    # --- 4. PUBLIC MESSAGING ---
                    elif p_type == "public_message":
                        if not username:
                            self.send_error(client_socket, "You must log in first.")
                            continue
                        msg = str(packet.get("message") or "").strip()
                        if not msg:
                            continue
                        if len(msg) > MAX_MESSAGE_LENGTH:
                            self.send_error(
                                client_socket,
                                f"Message exceeds maximum length of {MAX_MESSAGE_LENGTH} characters.",
                            )
                            continue
                        reply_to = self._sanitize_reply(packet.get("reply_to"))
                        out_pkt = create_packet(
                            "public_message",
                            sender=username,
                            message=msg,
                            extra={"reply_to": reply_to, "reactions": {}},
                        )
                        msg_id = self.database.save_message(
                            chat_type="public",
                            sender=username,
                            content=msg,
                            sent_time=out_pkt["timestamp"],
                            reply_to=reply_to,
                            status="delivered",
                        )
                        out_pkt["message_id"] = msg_id
                        self.broadcast(out_pkt)

                    # --- 5. PRIVATE MESSAGING (ONLINE, OFFLINE & E2EE) ---
                    elif p_type == "private_message":
                        if not username:
                            self.send_error(client_socket, "You must log in first.")
                            continue
                        target = str(packet.get("target") or "").strip()
                        msg = str(packet.get("message") or "").strip()
                        if not target or not msg:
                            continue
                        if target == username:
                            self.send_error(client_socket, "You cannot send a private message to yourself.")
                            continue
                        is_encrypted = bool(packet.get("encrypted", False))
                        max_len = MAX_MESSAGE_LENGTH * 4 if is_encrypted else MAX_MESSAGE_LENGTH
                        if len(msg) > max_len:
                            self.send_error(
                                client_socket,
                                f"Message exceeds maximum length of {MAX_MESSAGE_LENGTH} characters.",
                            )
                            continue
                        reply_to = self._sanitize_reply(packet.get("reply_to"))
                        self.send_private_message(
                            username,
                            target,
                            msg,
                            is_encrypted=is_encrypted,
                            reply_to=reply_to,
                        )

                    # --- 6. READ RECEIPTS ---
                    elif p_type == "mark_read":
                        if not username:
                            continue
                        peer = str(packet.get("target") or "").strip()
                        if not peer or peer == username:
                            continue
                        updated_ids = self.database.mark_dm_read(
                            sender=peer, recipient=username
                        )
                        if updated_ids:
                            peer_sock = self.get_client_socket(peer)
                            if peer_sock:
                                self.send_packet(
                                    peer_sock,
                                    create_packet(
                                        "receipt_update",
                                        sender="server",
                                        extra={
                                            "peer": username,
                                            "status": "read",
                                            "message_ids": updated_ids,
                                        },
                                    ),
                                )

                    # --- 7. REACTIONS ---
                    elif p_type == "react":
                        if not username:
                            continue
                        self._handle_reaction(client_socket, username, packet)

                    # --- 8. FILE / IMAGE SHARING ---
                    elif p_type == "file_message":
                        if not username:
                            self.send_error(client_socket, "You must log in first.")
                            continue
                        self._handle_file_message(client_socket, username, packet)

                    # --- 9. TYPING INDICATORS ---
                    elif p_type == "typing":
                        if not username:
                            continue
                        self._handle_typing(client_socket, username, packet)

                    # --- 10. MESSAGE HISTORY ---
                    elif p_type == "get_history":
                        if not username:
                            continue
                        chat_type = str(packet.get("chat_type") or "public")
                        room_name = packet.get("room")
                        target = packet.get("target")
                        history = self.database.get_message_history(
                            chat_type=chat_type,
                            limit=HISTORY_LIMIT,
                            room_name=room_name,
                            user1=username,
                            user2=target,
                        )
                        self.send_packet(
                            client_socket,
                            create_packet(
                                "history_response",
                                sender="server",
                                room=room_name,
                                target=target,
                                extra={"chat_type": chat_type, "messages": history},
                            ),
                        )

                    # --- 11. HEARTBEAT / LATENCY PING ---
                    elif p_type == "ping":
                        with self.lock:
                            online_count = len(self.clients)
                        self.send_packet(
                            client_socket,
                            create_packet(
                                "pong",
                                sender="server",
                                extra={
                                    "client_ts": packet.get("client_ts"),
                                    "online_count": online_count,
                                    "room_count": len(self.room_manager.get_all_rooms()),
                                    "tls": self.tls_enabled,
                                },
                            ),
                        )

                    # --- 12. ROOMS ---
                    elif p_type == "join_room":
                        if not username:
                            self.send_error(client_socket, "You must log in first.")
                            continue
                        ok_room, room_or_err = self.room_manager.validate_room_name(
                            packet.get("room")
                        )
                        if not ok_room:
                            self.send_error(client_socket, room_or_err)
                            continue

                        room_name = room_or_err
                        already_in = self.room_manager.is_user_in_room(username, room_name)
                        self.room_manager.add_user_to_room(username, room_name)
                        members = self.room_manager.get_users_in_room(room_name)
                        history = self.database.get_message_history(
                            "room", limit=HISTORY_LIMIT, room_name=room_name
                        )

                        self.send_packet(
                            client_socket,
                            create_packet(
                                "room_joined",
                                sender="server",
                                room=room_name,
                                message=f"Joined room #{room_name}.",
                                extra={"members": members, "history": history},
                            ),
                        )
                        self.send_room_list()

                        if not already_in:
                            self.broadcast_to_room(
                                room_name,
                                create_packet(
                                    "room_notice",
                                    sender="server",
                                    room=room_name,
                                    message=f"{username} joined #{room_name}.",
                                ),
                                exclude_socket=client_socket,
                            )

                    elif p_type == "leave_room":
                        if not username:
                            continue
                        room_name = str(packet.get("room") or "").strip()
                        if room_name and room_name != DEFAULT_ROOM:
                            self.room_manager.remove_user_from_room(username, room_name)
                            self.send_packet(
                                client_socket,
                                create_packet(
                                    "room_left",
                                    sender="server",
                                    room=room_name,
                                    message=f"Left room #{room_name}.",
                                ),
                            )
                            self.broadcast_to_room(
                                room_name,
                                create_packet(
                                    "room_notice",
                                    sender="server",
                                    room=room_name,
                                    message=f"{username} left #{room_name}.",
                                ),
                            )

                    elif p_type == "room_message":
                        if not username:
                            self.send_error(client_socket, "You must log in first.")
                            continue
                        room_name = str(packet.get("room") or "").strip()
                        msg = str(packet.get("message") or "").strip()
                        if not room_name or not msg:
                            continue
                        if len(msg) > MAX_MESSAGE_LENGTH:
                            self.send_error(
                                client_socket,
                                f"Message exceeds maximum length of {MAX_MESSAGE_LENGTH} characters.",
                            )
                            continue
                        if not self.room_manager.is_user_in_room(username, room_name):
                            self.send_error(
                                client_socket,
                                f"You must join room '#{room_name}' before sending messages.",
                            )
                            continue
                        reply_to = self._sanitize_reply(packet.get("reply_to"))
                        out_pkt = create_packet(
                            "room_message",
                            sender=username,
                            room=room_name,
                            message=msg,
                            extra={"reply_to": reply_to, "reactions": {}},
                        )
                        msg_id = self.database.save_message(
                            chat_type="room",
                            room_name=room_name,
                            sender=username,
                            content=msg,
                            sent_time=out_pkt["timestamp"],
                            reply_to=reply_to,
                            status="delivered",
                        )
                        out_pkt["message_id"] = msg_id
                        self.broadcast_to_room(room_name, out_pkt)

                    # --- 13. ADMIN COMMANDS ---
                    elif p_type == "kick":
                        if not username:
                            continue
                        target = str(packet.get("target") or "").strip()
                        ok, resp = self.admin_manager.kick_user(username, target)
                        self.send_packet(
                            client_socket,
                            create_packet(
                                "admin_response",
                                sender="server",
                                message=resp,
                                extra={"ok": ok},
                            ),
                        )

                    elif p_type == "ban":
                        if not username:
                            continue
                        target = str(packet.get("target") or "").strip()
                        reason = str(packet.get("message") or "No reason provided").strip()
                        ok, resp = self.admin_manager.ban_user(username, target, reason)
                        self.send_packet(
                            client_socket,
                            create_packet(
                                "admin_response",
                                sender="server",
                                message=resp,
                                extra={"ok": ok},
                            ),
                        )

                    elif p_type == "unban":
                        if not username:
                            continue
                        target = str(packet.get("target") or "").strip()
                        ok, resp = self.admin_manager.unban_user(username, target)
                        self.send_packet(
                            client_socket,
                            create_packet(
                                "admin_response",
                                sender="server",
                                message=resp,
                                extra={"ok": ok},
                            ),
                        )

                    # --- 14. LOGOUT ---
                    elif p_type == "logout":
                        return

        except OSError:
            pass
        except Exception as exc:
            print(f"[CLIENT ERROR] {username or client_address}: {exc}")
        finally:
            self.remove_client(client_socket)

    def _handle_reaction(self, client_socket, username, packet):
        msg_id = packet.get("message_id")
        emoji = str(packet.get("emoji") or "").strip()[:8]
        if not msg_id or not emoji:
            return

        msg_row = self.database.get_message_by_id(msg_id)
        if not msg_row:
            return

        reactions = self.database.toggle_reaction(msg_id, username, emoji)
        chat_type = msg_row["chat_type"]
        room_name = msg_row.get("room_name")
        msg_sender = msg_row.get("sender")
        msg_recipient = msg_row.get("recipient")

        update_pkt = create_packet(
            "reaction_update",
            sender=username,
            room=room_name,
            extra={
                "message_id": int(msg_id),
                "chat_type": chat_type,
                "reactions": reactions,
                "msg_sender": msg_sender,
                "msg_recipient": msg_recipient,
            },
        )
        if chat_type == "public":
            self.broadcast(update_pkt)
        elif chat_type == "room" and room_name:
            self.broadcast_to_room(room_name, update_pkt)
        elif chat_type == "private":
            for participant in {msg_sender, msg_recipient}:
                if participant:
                    sock = self.get_client_socket(participant)
                    if sock:
                        self.send_packet(sock, update_pkt)

    def _handle_file_message(self, client_socket, username, packet):
        chat_type = str(packet.get("chat_type") or "public")
        raw_name = str(packet.get("filename") or "").strip()
        filename = os.path.basename(raw_name)
        file_data = packet.get("file_data")
        caption = str(packet.get("message") or "").strip()

        if not filename or not isinstance(file_data, str) or not file_data:
            self.send_error(client_socket, "Invalid file attachment.")
            return

        try:
            decoded = base64.b64decode(file_data.encode("ascii"), validate=True)
        except Exception:
            self.send_error(client_socket, "Corrupted file attachment encoding.")
            return

        file_size = len(decoded)
        if file_size == 0 or file_size > MAX_FILE_SIZE_BYTES:
            max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
            self.send_error(
                client_socket,
                f"File size must be between 1 byte and {max_mb} MB.",
            )
            return

        room_name = str(packet.get("room") or "").strip() or None
        target = str(packet.get("target") or "").strip() or None

        out_pkt = create_packet(
            "file_message",
            sender=username,
            target=target,
            room=room_name,
            message=caption,
            extra={
                "chat_type": chat_type,
                "filename": filename,
                "file_size": file_size,
                "file_data": file_data,
                "reactions": {},
            },
        )

        if chat_type == "public":
            msg_id = self.database.save_message(
                chat_type="public",
                sender=username,
                content=caption or f"Shared file: {filename}",
                sent_time=out_pkt["timestamp"],
                attachment_name=filename,
                attachment_size=file_size,
                status="delivered",
            )
            out_pkt["message_id"] = msg_id
            self.broadcast(out_pkt)
        elif chat_type == "room":
            if not room_name or not self.room_manager.is_user_in_room(username, room_name):
                self.send_error(client_socket, f"Join room '#{room_name}' before sharing files.")
                return
            msg_id = self.database.save_message(
                chat_type="room",
                room_name=room_name,
                sender=username,
                content=caption or f"Shared file: {filename}",
                sent_time=out_pkt["timestamp"],
                attachment_name=filename,
                attachment_size=file_size,
                status="delivered",
            )
            out_pkt["message_id"] = msg_id
            self.broadcast_to_room(room_name, out_pkt)
        elif chat_type == "private":
            if not target or target == username:
                self.send_error(client_socket, "Invalid recipient for file transfer.")
                return
            with self.lock:
                target_sock = self.clients.get(target)
                sender_sock = self.clients.get(username)
            if not target_sock:
                self.send_error(client_socket, f"User '{target}' must be online to receive binary files.")
                return
            msg_id = self.database.save_message(
                chat_type="private",
                sender=username,
                recipient=target,
                content=caption or f"Shared file: {filename}",
                sent_time=out_pkt["timestamp"],
                attachment_name=filename,
                attachment_size=file_size,
                status="delivered",
            )
            out_pkt["message_id"] = msg_id
            out_pkt["status"] = "delivered"
            if not self.send_packet(target_sock, out_pkt):
                self.remove_client(target_sock)
                self.send_error(client_socket, f"Could not deliver file: '{target}' disconnected.")
                return
            if sender_sock and sender_sock != target_sock:
                if not self.send_packet(sender_sock, out_pkt):
                    self.remove_client(sender_sock)

    def _handle_typing(self, client_socket, username, packet):
        chat_type = str(packet.get("chat_type") or "public")
        is_typing = bool(packet.get("is_typing", False))
        room_name = packet.get("room")
        target = packet.get("target")

        out_pkt = create_packet(
            "typing",
            sender=username,
            target=target,
            room=room_name,
            extra={"chat_type": chat_type, "is_typing": is_typing},
        )
        if chat_type == "public":
            self.broadcast(out_pkt, exclude_socket=client_socket)
        elif chat_type == "room" and room_name:
            if self.room_manager.is_user_in_room(username, room_name):
                self.broadcast_to_room(room_name, out_pkt, exclude_socket=client_socket)
        elif chat_type == "private" and target:
            target_sock = self.get_client_socket(target)
            if target_sock and target_sock != client_socket:
                self.send_packet(target_sock, out_pkt)

    def send_private_message(self, sender, target, msg, is_encrypted=False, reply_to=None):
        with self.lock:
            target_sock = self.clients.get(target)
            sender_sock = self.clients.get(sender)

        # Allow offline DMs to any registered user!
        if not target_sock and not self.database.get_user(target):
            if sender_sock:
                self.send_error(sender_sock, f"User '{target}' does not exist.")
            return

        status = "delivered" if target_sock else "sent"
        pkt = create_packet(
            "private_message",
            sender=sender,
            target=target,
            message=msg,
            extra={
                "encrypted": bool(is_encrypted),
                "reply_to": reply_to,
                "reactions": {},
                "status": status,
            },
        )
        msg_id = self.database.save_message(
            chat_type="private",
            sender=sender,
            recipient=target,
            content=msg,
            sent_time=pkt["timestamp"],
            is_encrypted=is_encrypted,
            reply_to=reply_to,
            status=status,
        )
        pkt["message_id"] = msg_id

        if target_sock:
            if not self.send_packet(target_sock, pkt):
                self.remove_client(target_sock)
                # Stored in DB as sent so recipient receives it when back online
                pkt["status"] = "sent"

        if sender_sock and sender_sock != target_sock:
            if not self.send_packet(sender_sock, pkt):
                self.remove_client(sender_sock)

    def remove_client(self, client_socket):
        with self.lock:
            username = self.client_usernames.pop(client_socket, None)
            if username and self.clients.get(username) is client_socket:
                del self.clients[username]
            self.socket_locks.pop(client_socket, None)

        try:
            client_socket.close()
        except OSError:
            pass

        if username:
            self.room_manager.remove_user_from_all_rooms(username)
            print(f"[LEFT] {username} disconnected.")
            self.broadcast(
                create_packet("leave_notice", sender="server", message=f"{username} left the chat.")
            )
            self.send_user_list()

    def broadcast(self, packet, exclude_socket=None):
        with self.lock:
            recipients = list(self.clients.values())

        dead_sockets = []
        for sock in recipients:
            if sock == exclude_socket:
                continue
            if not self.send_packet(sock, packet):
                dead_sockets.append(sock)

        for dead in dead_sockets:
            self.remove_client(dead)

    def broadcast_to_room(self, room_name, packet, exclude_socket=None):
        members = self.room_manager.get_users_in_room(room_name)
        with self.lock:
            recipients = [
                self.clients[user]
                for user in members
                if user in self.clients and self.clients[user] != exclude_socket
            ]

        dead_sockets = []
        for sock in recipients:
            if not self.send_packet(sock, packet):
                dead_sockets.append(sock)

        for dead in dead_sockets:
            self.remove_client(dead)

    def send_user_list(self, exclude_socket=None):
        if not self.is_running:
            return
        online_users, offline_users, public_keys = self._build_directory_snapshot()
        pkt = create_packet(
            "user_list",
            sender="server",
            extra={
                "users": online_users,
                "offline_users": offline_users,
                "public_keys": public_keys,
            },
        )
        self.broadcast(pkt, exclude_socket=exclude_socket)

    def send_room_list(self):
        rooms = self.room_manager.get_all_rooms()
        pkt = create_packet("room_list", sender="server", extra={"rooms": rooms})
        self.broadcast(pkt)
