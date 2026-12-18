# server/database.py

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading

import pymysql

from shared.config import (
    ADMIN_USERNAME,
    DB_BACKEND,
    DB_HOST,
    DB_NAME,
    DB_PASSWORD,
    DB_PORT,
    DB_USER,
    SQLITE_PATH,
)


def hash_password(password: str) -> str:
    """Hash a password using scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${salt.hex()}${derived.hex()}"


def verify_password(stored_password: str, plain_password: str):
    """
    Verify plain_password against stored_password.
    Returns (is_valid: bool, needs_upgrade: bool).
    Supports legacy plaintext rows and flags them for automatic upgrade.
    """
    if not isinstance(stored_password, str):
        stored_password = str(stored_password)

    if stored_password.startswith("scrypt$"):
        parts = stored_password.split("$")
        if len(parts) != 3:
            return False, False
        try:
            salt = bytes.fromhex(parts[1])
            expected = bytes.fromhex(parts[2])
        except ValueError:
            return False, False

        derived = hashlib.scrypt(
            plain_password.encode("utf-8"),
            salt=salt,
            n=2**14,
            r=8,
            p=1,
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected), False

    is_valid = hmac.compare_digest(stored_password, str(plain_password))
    return is_valid, is_valid


class Database:
    """Thread-safe database layer supporting MySQL (default) and SQLite."""

    def __init__(self, backend=None, sqlite_path=None):
        self.backend = (backend or DB_BACKEND).lower()
        self.sqlite_path = sqlite_path or SQLITE_PATH
        self.lock = threading.RLock()
        self.connection = None

        self.mysql_config = {
            "host": DB_HOST,
            "user": DB_USER,
            "password": DB_PASSWORD,
            "database": DB_NAME,
            "port": DB_PORT,
            "cursorclass": pymysql.cursors.DictCursor,
            "autocommit": True,
            "connect_timeout": 5,
            "charset": "utf8mb4",
        }

        self.connect()
        self.ensure_schema()

    def connect(self):
        with self.lock:
            if self.backend == "sqlite":
                self.connection = sqlite3.connect(
                    self.sqlite_path,
                    check_same_thread=False,
                )
                self.connection.row_factory = sqlite3.Row
                return

            try:
                self.connection = pymysql.connect(**self.mysql_config)
            except pymysql.err.OperationalError as exc:
                if exc.args and exc.args[0] == 1049:
                    self._create_mysql_database()
                    self.connection = pymysql.connect(**self.mysql_config)
                    return
                raise RuntimeError(
                    f"Could not connect to MySQL at {DB_HOST}:{DB_PORT}/{DB_NAME}: {exc}. "
                    "Ensure MySQL (XAMPP/WAMP) is running, "
                    "or set VIBECHAT_DB_BACKEND=sqlite to use local SQLite storage."
                ) from exc

    def _create_mysql_database(self):
        if not re.fullmatch(r"[A-Za-z0-9_]+", DB_NAME):
            raise RuntimeError(f"Invalid database name: '{DB_NAME}'")

        bootstrap_config = dict(self.mysql_config)
        bootstrap_config.pop("database", None)
        try:
            conn = pymysql.connect(**bootstrap_config)
            try:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )
                print(f"[DATABASE] Created MySQL database '{DB_NAME}'.")
            finally:
                conn.close()
        except pymysql.err.OperationalError as exc:
            raise RuntimeError(
                f"Could not create MySQL database '{DB_NAME}' at {DB_HOST}:{DB_PORT}: {exc}."
            ) from exc

    def _placeholder(self):
        return "?" if self.backend == "sqlite" else "%s"

    def _execute(
        self,
        query,
        params=(),
        fetchone=False,
        fetchall=False,
        return_lastrowid=False,
    ):
        with self.lock:
            if self.backend == "sqlite":
                cursor = self.connection.cursor()
                try:
                    cursor.execute(query, params)
                    self.connection.commit()
                    if return_lastrowid:
                        return cursor.lastrowid
                    if fetchone:
                        row = cursor.fetchone()
                        return dict(row) if row is not None else None
                    if fetchall:
                        return [dict(row) for row in cursor.fetchall()]
                    return cursor.rowcount
                except Exception:
                    self.connection.rollback()
                    raise
                finally:
                    cursor.close()

            try:
                self.connection.ping(reconnect=True)
            except Exception:
                self.connect()

            cursor = self.connection.cursor()
            try:
                cursor.execute(query, params)
                if return_lastrowid:
                    return cursor.lastrowid
                if fetchone:
                    return cursor.fetchone()
                if fetchall:
                    return list(cursor.fetchall())
                return cursor.rowcount
            finally:
                cursor.close()

    def _safe_alter(self, sql):
        try:
            self._execute(sql)
        except Exception:
            pass

    def ensure_schema(self):
        with self.lock:
            if self.backend == "sqlite":
                self._execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT UNIQUE NOT NULL,
                        password TEXT NOT NULL,
                        is_admin INTEGER NOT NULL DEFAULT 0,
                        public_key TEXT DEFAULT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                self._execute(
                    """
                    CREATE TABLE IF NOT EXISTS banned_users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT UNIQUE NOT NULL,
                        banned_by TEXT NOT NULL,
                        reason TEXT NOT NULL DEFAULT 'No reason provided',
                        banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                self._execute(
                    """
                    CREATE TABLE IF NOT EXISTS messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chat_type TEXT NOT NULL,
                        room_name TEXT DEFAULT NULL,
                        sender TEXT NOT NULL,
                        recipient TEXT DEFAULT NULL,
                        content TEXT NOT NULL,
                        attachment_name TEXT DEFAULT NULL,
                        attachment_size INTEGER DEFAULT NULL,
                        is_encrypted INTEGER NOT NULL DEFAULT 0,
                        reply_to_id INTEGER DEFAULT NULL,
                        reply_sender TEXT DEFAULT NULL,
                        reply_preview TEXT DEFAULT NULL,
                        status TEXT NOT NULL DEFAULT 'sent',
                        sent_time TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                self._execute(
                    """
                    CREATE TABLE IF NOT EXISTS message_reactions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        message_id INTEGER NOT NULL,
                        username TEXT NOT NULL,
                        emoji TEXT NOT NULL,
                        UNIQUE(message_id, username, emoji)
                    )
                    """
                )
                self._safe_alter("ALTER TABLE users ADD COLUMN public_key TEXT DEFAULT NULL")
                self._safe_alter("ALTER TABLE messages ADD COLUMN is_encrypted INTEGER NOT NULL DEFAULT 0")
                self._safe_alter("ALTER TABLE messages ADD COLUMN reply_to_id INTEGER DEFAULT NULL")
                self._safe_alter("ALTER TABLE messages ADD COLUMN reply_sender TEXT DEFAULT NULL")
                self._safe_alter("ALTER TABLE messages ADD COLUMN reply_preview TEXT DEFAULT NULL")
                self._safe_alter("ALTER TABLE messages ADD COLUMN status TEXT NOT NULL DEFAULT 'sent'")
                return

            # MySQL schema creation & non-destructive column migrations
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    username VARCHAR(64) UNIQUE NOT NULL,
                    password VARCHAR(255) NOT NULL,
                    is_admin TINYINT(1) NOT NULL DEFAULT 0,
                    public_key TEXT DEFAULT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS banned_users (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    username VARCHAR(64) UNIQUE NOT NULL,
                    banned_by VARCHAR(64) NOT NULL,
                    reason VARCHAR(255) NOT NULL DEFAULT 'No reason provided',
                    banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    chat_type VARCHAR(16) NOT NULL,
                    room_name VARCHAR(64) DEFAULT NULL,
                    sender VARCHAR(64) NOT NULL,
                    recipient VARCHAR(64) DEFAULT NULL,
                    content TEXT NOT NULL,
                    attachment_name VARCHAR(255) DEFAULT NULL,
                    attachment_size INT DEFAULT NULL,
                    is_encrypted TINYINT(1) NOT NULL DEFAULT 0,
                    reply_to_id INT DEFAULT NULL,
                    reply_sender VARCHAR(64) DEFAULT NULL,
                    reply_preview VARCHAR(200) DEFAULT NULL,
                    status VARCHAR(16) NOT NULL DEFAULT 'sent',
                    sent_time VARCHAR(16) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_chat_lookup (chat_type, room_name, sender, recipient)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS message_reactions (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    message_id INT NOT NULL,
                    username VARCHAR(64) NOT NULL,
                    emoji VARCHAR(16) NOT NULL,
                    UNIQUE KEY uniq_reaction (message_id, username, emoji),
                    INDEX idx_msg_react (message_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )

            self._safe_alter("ALTER TABLE users MODIFY COLUMN password VARCHAR(255) NOT NULL")
            self._safe_alter("ALTER TABLE users ADD COLUMN is_admin TINYINT(1) NOT NULL DEFAULT 0")
            self._safe_alter("ALTER TABLE users ADD COLUMN public_key TEXT DEFAULT NULL")
            self._safe_alter("ALTER TABLE messages ADD COLUMN is_encrypted TINYINT(1) NOT NULL DEFAULT 0")
            self._safe_alter("ALTER TABLE messages ADD COLUMN reply_to_id INT DEFAULT NULL")
            self._safe_alter("ALTER TABLE messages ADD COLUMN reply_sender VARCHAR(64) DEFAULT NULL")
            self._safe_alter("ALTER TABLE messages ADD COLUMN reply_preview VARCHAR(200) DEFAULT NULL")
            self._safe_alter("ALTER TABLE messages ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'sent'")

    # --- Users & E2EE Keys ---
    def get_user(self, username):
        ph = self._placeholder()
        try:
            return self._execute(
                f"SELECT * FROM users WHERE username={ph}",
                (username,),
                fetchone=True,
            )
        except Exception as exc:
            print(f"[SQL ERROR] Failed fetching user {username}: {exc}")
            return None

    def register_user(self, username, password, is_admin=None, public_key=None):
        ph = self._placeholder()
        if is_admin is None:
            is_admin = 1 if username.lower() == ADMIN_USERNAME.lower() else 0
        else:
            is_admin = 1 if is_admin else 0

        hashed = hash_password(password)
        try:
            self._execute(
                f"INSERT INTO users (username, password, is_admin, public_key) "
                f"VALUES ({ph}, {ph}, {ph}, {ph})",
                (username, hashed, is_admin, public_key),
            )
            return True
        except Exception as exc:
            print(f"[SQL ERROR] Registration failed for {username}: {exc}")
            return False

    def set_public_key(self, username, public_key):
        if not public_key:
            return False
        ph = self._placeholder()
        try:
            self._execute(
                f"UPDATE users SET public_key={ph} WHERE username={ph}",
                (public_key, username),
            )
            return True
        except Exception as exc:
            print(f"[SQL ERROR] Failed updating public key for {username}: {exc}")
            return False

    def get_all_users_with_keys(self):
        try:
            return self._execute(
                "SELECT username, public_key, is_admin FROM users ORDER BY username ASC",
                fetchall=True,
            )
        except Exception as exc:
            print(f"[SQL ERROR] Failed listing users: {exc}")
            return []

    def verify_login(self, username, password):
        user = self.get_user(username)
        if not user:
            return False

        is_valid, needs_upgrade = verify_password(user["password"], password)
        if is_valid and needs_upgrade:
            ph = self._placeholder()
            try:
                self._execute(
                    f"UPDATE users SET password={ph} WHERE username={ph}",
                    (hash_password(password), username),
                )
            except Exception as exc:
                print(f"[SQL WARNING] Could not upgrade password hash for {username}: {exc}")
        return is_valid

    def is_admin(self, username):
        user = self.get_user(username)
        if not user:
            return False
        return bool(user.get("is_admin")) or username.lower() == ADMIN_USERNAME.lower()

    # --- Bans ---
    def get_ban_info(self, username):
        ph = self._placeholder()
        try:
            return self._execute(
                f"SELECT * FROM banned_users WHERE username={ph}",
                (username,),
                fetchone=True,
            )
        except Exception as exc:
            print(f"[SQL ERROR] Failed checking ban status for {username}: {exc}")
            return None

    def is_user_banned(self, username):
        return self.get_ban_info(username) is not None

    def ban_user(self, username, banned_by, reason="No reason provided"):
        ph = self._placeholder()
        try:
            self._execute(
                f"INSERT INTO banned_users (username, banned_by, reason) VALUES ({ph}, {ph}, {ph})",
                (username, banned_by, reason or "No reason provided"),
            )
            return True
        except Exception as exc:
            print(f"[SQL ERROR] Failed banning {username}: {exc}")
            return False

    def unban_user(self, username):
        ph = self._placeholder()
        try:
            deleted = self._execute(
                f"DELETE FROM banned_users WHERE username={ph}",
                (username,),
            )
            return deleted > 0
        except Exception as exc:
            print(f"[SQL ERROR] Failed unbanning {username}: {exc}")
            return False

    # --- Messages, Receipts & Reactions ---
    def save_message(
        self,
        chat_type,
        sender,
        content,
        sent_time,
        room_name=None,
        recipient=None,
        attachment_name=None,
        attachment_size=None,
        is_encrypted=False,
        reply_to=None,
        status="sent",
    ):
        ph = self._placeholder()
        reply_to_id = reply_to.get("id") if isinstance(reply_to, dict) else None
        reply_sender = reply_to.get("sender") if isinstance(reply_to, dict) else None
        reply_preview = (
            str(reply_to.get("preview") or "")[:200]
            if isinstance(reply_to, dict)
            else None
        )
        try:
            return self._execute(
                f"""
                INSERT INTO messages (
                    chat_type, room_name, sender, recipient,
                    content, attachment_name, attachment_size,
                    is_encrypted, reply_to_id, reply_sender, reply_preview,
                    status, sent_time
                )
                VALUES (
                    {ph}, {ph}, {ph}, {ph},
                    {ph}, {ph}, {ph},
                    {ph}, {ph}, {ph}, {ph},
                    {ph}, {ph}
                )
                """,
                (
                    chat_type,
                    room_name,
                    sender,
                    recipient,
                    content,
                    attachment_name,
                    attachment_size,
                    1 if is_encrypted else 0,
                    reply_to_id,
                    reply_sender,
                    reply_preview,
                    status,
                    sent_time,
                ),
                return_lastrowid=True,
            )
        except Exception as exc:
            print(f"[SQL ERROR] Failed saving message: {exc}")
            return None

    def get_message_by_id(self, message_id):
        ph = self._placeholder()
        try:
            return self._execute(
                f"SELECT * FROM messages WHERE id={ph}",
                (int(message_id),),
                fetchone=True,
            )
        except Exception as exc:
            print(f"[SQL ERROR] Failed fetching message {message_id}: {exc}")
            return None

    def mark_dm_delivered(self, recipient):
        """Mark pending offline DMs to recipient as 'delivered'. Returns {sender: [ids]}."""
        ph = self._placeholder()
        try:
            rows = self._execute(
                f"""
                SELECT id, sender FROM messages
                WHERE chat_type = 'private' AND recipient = {ph} AND status = 'sent'
                """,
                (recipient,),
                fetchall=True,
            )
            if not rows:
                return {}
            self._execute(
                f"""
                UPDATE messages SET status = 'delivered'
                WHERE chat_type = 'private' AND recipient = {ph} AND status = 'sent'
                """,
                (recipient,),
            )
            by_sender = {}
            for r in rows:
                by_sender.setdefault(r["sender"], []).append(r["id"])
            return by_sender
        except Exception as exc:
            print(f"[SQL ERROR] Failed marking DMs delivered: {exc}")
            return {}

    def mark_dm_read(self, sender, recipient):
        """Mark DMs from sender -> recipient as 'read'. Returns updated message IDs."""
        ph = self._placeholder()
        try:
            rows = self._execute(
                f"""
                SELECT id FROM messages
                WHERE chat_type = 'private'
                  AND sender = {ph}
                  AND recipient = {ph}
                  AND status != 'read'
                """,
                (sender, recipient),
                fetchall=True,
            )
            if not rows:
                return []
            self._execute(
                f"""
                UPDATE messages SET status = 'read'
                WHERE chat_type = 'private'
                  AND sender = {ph}
                  AND recipient = {ph}
                  AND status != 'read'
                """,
                (sender, recipient),
            )
            return [r["id"] for r in rows]
        except Exception as exc:
            print(f"[SQL ERROR] Failed marking DMs read: {exc}")
            return []

    def get_unread_dm_counts(self, recipient):
        ph = self._placeholder()
        try:
            rows = self._execute(
                f"""
                SELECT sender, COUNT(*) AS cnt FROM messages
                WHERE chat_type = 'private'
                  AND recipient = {ph}
                  AND status != 'read'
                GROUP BY sender
                """,
                (recipient,),
                fetchall=True,
            )
            return {r["sender"]: int(r["cnt"]) for r in rows}
        except Exception as exc:
            print(f"[SQL ERROR] Failed counting unread DMs: {exc}")
            return {}

    def toggle_reaction(self, message_id, username, emoji):
        ph = self._placeholder()
        try:
            existing = self._execute(
                f"""
                SELECT id FROM message_reactions
                WHERE message_id={ph} AND username={ph} AND emoji={ph}
                """,
                (int(message_id), username, emoji),
                fetchone=True,
            )
            if existing:
                self._execute(
                    f"DELETE FROM message_reactions WHERE id={ph}",
                    (existing["id"],),
                )
            else:
                self._execute(
                    f"""
                    INSERT INTO message_reactions (message_id, username, emoji)
                    VALUES ({ph}, {ph}, {ph})
                    """,
                    (int(message_id), username, emoji),
                )
            return self.get_reactions_for_messages([int(message_id)]).get(int(message_id), {})
        except Exception as exc:
            print(f"[SQL ERROR] Failed toggling reaction: {exc}")
            return {}

    def get_reactions_for_messages(self, message_ids):
        if not message_ids:
            return {}
        ph = self._placeholder()
        placeholders = ",".join([ph] * len(message_ids))
        try:
            rows = self._execute(
                f"""
                SELECT message_id, username, emoji FROM message_reactions
                WHERE message_id IN ({placeholders})
                ORDER BY id ASC
                """,
                tuple(int(mid) for mid in message_ids),
                fetchall=True,
            )
            result = {}
            for r in rows:
                mid = int(r["message_id"])
                result.setdefault(mid, {}).setdefault(r["emoji"], []).append(r["username"])
            return result
        except Exception as exc:
            print(f"[SQL ERROR] Failed loading reactions: {exc}")
            return {}

    def get_message_history(
        self,
        chat_type,
        limit=50,
        room_name=None,
        user1=None,
        user2=None,
    ):
        ph = self._placeholder()
        cols = (
            "id, chat_type, room_name, sender, recipient, content, "
            "attachment_name, attachment_size, is_encrypted, "
            "reply_to_id, reply_sender, reply_preview, status, sent_time"
        )
        try:
            if chat_type == "public":
                rows = self._execute(
                    f"""
                    SELECT {cols} FROM messages
                    WHERE chat_type = 'public'
                    ORDER BY id DESC
                    LIMIT {ph}
                    """,
                    (int(limit),),
                    fetchall=True,
                )
            elif chat_type == "room":
                rows = self._execute(
                    f"""
                    SELECT {cols} FROM messages
                    WHERE chat_type = 'room' AND room_name = {ph}
                    ORDER BY id DESC
                    LIMIT {ph}
                    """,
                    (room_name, int(limit)),
                    fetchall=True,
                )
            elif chat_type == "private":
                rows = self._execute(
                    f"""
                    SELECT {cols} FROM messages
                    WHERE chat_type = 'private'
                      AND (
                          (sender = {ph} AND recipient = {ph})
                          OR (sender = {ph} AND recipient = {ph})
                      )
                    ORDER BY id DESC
                    LIMIT {ph}
                    """,
                    (user1, user2, user2, user1, int(limit)),
                    fetchall=True,
                )
            else:
                return []

            rows.reverse()
            reactions_map = self.get_reactions_for_messages([r["id"] for r in rows])
            for r in rows:
                r["is_encrypted"] = bool(r.get("is_encrypted"))
                r["reactions"] = reactions_map.get(r["id"], {})
                if r.get("reply_to_id") or r.get("reply_preview"):
                    r["reply_to"] = {
                        "id": r.get("reply_to_id"),
                        "sender": r.get("reply_sender"),
                        "preview": r.get("reply_preview"),
                    }
                else:
                    r["reply_to"] = None
            return rows
        except Exception as exc:
            print(f"[SQL ERROR] Failed fetching history: {exc}")
            return []

    def close(self):
        with self.lock:
            if self.connection:
                try:
                    self.connection.close()
                except Exception:
                    pass
                self.connection = None
