# shared/config.py

import os

HOST = os.getenv("VIBECHAT_HOST", "127.0.0.1")
PORT = int(os.getenv("VIBECHAT_PORT", "5000"))
DISCOVERY_PORT = int(os.getenv("VIBECHAT_DISCOVERY_PORT", "5001"))
BUFFER_SIZE = 8192
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB max attachment size
MAX_BUFFER_SIZE = 10 * 1024 * 1024     # 10 MB max pending frame buffer (accommodates base64 files)
ENCODING = "utf-8"

DEFAULT_ROOM = "General"
ADMIN_USERNAME = os.getenv("VIBECHAT_ADMIN_USERNAME", "admin")

# Optional TLS encryption (disabled by default for zero-setup local demos)
TLS_ENABLED = os.getenv("VIBECHAT_TLS", "0").lower() in ("1", "true", "yes")
TLS_CERT_FILE = os.getenv("VIBECHAT_TLS_CERT", "")
TLS_KEY_FILE = os.getenv("VIBECHAT_TLS_KEY", "")

# Database configuration (defaults to local XAMPP/WAMP MySQL)
DB_BACKEND = os.getenv("VIBECHAT_DB_BACKEND", "mysql").lower()
DB_HOST = os.getenv("VIBECHAT_DB_HOST", "localhost")
DB_PORT = int(os.getenv("VIBECHAT_DB_PORT", "3306"))
DB_USER = os.getenv("VIBECHAT_DB_USER", "root")
DB_PASSWORD = os.getenv("VIBECHAT_DB_PASSWORD", "")
DB_NAME = os.getenv("VIBECHAT_DB_NAME", "chat_app_db")
SQLITE_PATH = os.getenv("VIBECHAT_SQLITE_PATH", "vibechat.db")

# Auth & validation limits
MIN_USERNAME_LENGTH = 2
MAX_USERNAME_LENGTH = 24
MIN_PASSWORD_LENGTH = 4
MAX_MESSAGE_LENGTH = 2000
MAX_LOGIN_ATTEMPTS = 5
HISTORY_LIMIT = 50
