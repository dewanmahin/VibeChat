# VibeChat

A real-time, multi-client desktop chat application built from scratch using **Python TCP/TLS & UDP sockets**, **PySide6**, and **MySQL** (with automatic database creation and an optional zero-setup **SQLite** backend).

![VibeChat Dark Mode](screenshots/ChatScreenDark.png)

---

## Highlights & Features

### Networking & Protocol
- **Custom NDJSON TCP Protocol:** Multi-threaded TCP server using binary-safe UTF-8 newline-delimited JSON framing (`shared/protocol.py`), per-socket write locks, and a 10 MB buffer cap.
- **UDP Broadcast LAN Auto-Discovery:** Server advertises itself on UDP port `5001` (`shared/discovery.py`); clients click **Scan LAN** on the Sign In screen to discover local servers automatically without typing IP addresses.
- **Live Telemetry & Packet Sniffer:** Heartbeat `ping`/`pong` displays real-time RTT latency in the topbar (`● Connected · 2 ms`). Clicking it opens the **Network Inspector** (`/stats` & `/packets`) showing transport mode, uptime, TX/RX packet counts, byte throughput, E2EE fingerprint, and a live raw `TX`/`RX` JSON packet log (with passwords masked).
- **Optional TLS Encryption:** Wrap client-server sockets with Python `ssl.SSLContext` via `VIBECHAT_TLS=1`.

### Security & Privacy
- **End-to-End Encrypted Private DMs (E2EE):** RFC 3526 **2048-bit Diffie-Hellman** key exchange + **HKDF-SHA256** + authenticated **Encrypt-then-MAC (`HMAC-SHA256`)** (`shared/e2ee.py`). Private keys stay strictly local on each client (`~/.vibechat_keys/`); the server and MySQL database only store ciphertext (`e2ee$v1$...`), even for offline DMs.
- **Salted `scrypt` Authentication:** Separate **Sign In** and **Create Account** flows with input validation, brute-force attempt throttling, and automatic hash upgrade for legacy plaintext rows.

### Messaging & Desktop UX
- **Public Chat, Custom Rooms & Offline DMs:** Dedicated per-conversation histories, room creation/joining/leaving (`#General`, plus custom rooms), live unread counters, and messaging to offline registered users.
- **Delivery & Read Receipts:** `✓` Sent (stored for offline delivery) → `✓✓` Delivered → Blue `✓✓` Read.
- **Replies, Reactions, Typing & Search:** Right-click any message to quote-reply or toggle live emoji reactions (`👍`, `❤️`, `🔥`, `😂`, `🎉`), live typing indicators, built-in emoji picker, and instant `Ctrl+F` search.
- **File & Image Sharing (up to 5 MB):** Transfer binary attachments over TCP with inline rounded image previews and one-click **Save** download cards.
- **Admin Moderation:** Right-click user context menus (and `/kick`, `/ban`, `/unban` commands) backed by persistent database bans.
- **Light & Dark Themes:** One-click theme switcher saved locally (`~/.vibechat_prefs.json`), inside a single persistent OS window (`QStackedWidget`).

---

## Screenshots

| Splash Screen | Sign In & LAN Discovery |
| :---: | :---: |
| ![Splash Screen](screenshots/splashScreen.png) | ![Sign In Screen](screenshots/LoginScreen.png) |

| Chat Workspace (Light) | Live Network Inspector & Packet Log |
| :---: | :---: |
| ![Chat Light](screenshots/ChatScreen.png) | ![Network Inspector](screenshots/NetworkInspector.png) |

---

## Project Structure

```text
VibeChat/
├── main_server.py                 # Server entry point
├── main_client.py                 # Desktop GUI client entry point
├── test_client_step1.py           # Interactive CLI client
├── schema.sql                     # MySQL / phpMyAdmin schema
├── requirements.txt               # Python dependencies (PySide6, PyMySQL)
├── shared/
│   ├── config.py                  # Environment-configurable settings
│   ├── protocol.py                # Byte-safe newline-delimited JSON framing
│   ├── e2ee.py                    # 2048-bit DH + HKDF-SHA256 + Encrypt-then-MAC
│   └── discovery.py               # UDP broadcast LAN auto-discovery
├── server/
│   ├── server_main.py             # Multi-threaded TCP/TLS chat server
│   ├── database.py                # Thread-safe MySQL / SQLite persistence
│   ├── room_manager.py            # Thread-safe room membership manager
│   └── admin_manager.py           # Admin kick / ban / unban moderation
├── client/
│   ├── client_main.py             # Qt application bootstrap
│   ├── network_client.py          # Async socket client, E2EE & packet logger
│   ├── preferences.py             # Local Light/Dark theme persistence
│   ├── controllers/               # LoginController & ChatController
│   └── ui/
│       ├── main_window.py         # Single persistent window (QStackedWidget)
│       ├── splash_screen.py       # Animated splash screen
│       ├── login_window.py        # Sign In / Create Account + LAN scanner
│       ├── chat_window.py         # Multi-conversation chat workspace
│       ├── widgets/               # MessageBubble, UserListItem, RoomListItem, NetworkInspector
│       └── assets/styles/         # theme.qss (Light) & theme_dark.qss (Dark)
├── tests/
│   └── test_vibechat.py           # 14 automated unit, integration & UI tests
└── screenshots/                   # Application screenshots
```

---

## Quick Start

### 1. Clone & Install Dependencies
```bash
git clone https://github.com/dewanmahin/VibeChat.git
cd VibeChat
pip install -r requirements.txt
```

### 2. Start the Server

**Option A — MySQL (XAMPP / WAMP, default):**
Start MySQL in XAMPP/WAMP and run:
```bash
python main_server.py
```
The server automatically creates the `chat_app_db` database and all tables (`users`, `banned_users`, `messages`, `message_reactions`) on startup.

**Option B — Local SQLite (zero setup):**
```powershell
$env:VIBECHAT_DB_BACKEND = "sqlite"
python main_server.py
```

**Optional — LAN & TLS Mode:**
```powershell
$env:VIBECHAT_HOST = "0.0.0.0"
# Optional TLS:
# $env:VIBECHAT_TLS = "1"
# $env:VIBECHAT_TLS_CERT = "cert.pem"
# $env:VIBECHAT_TLS_KEY = "key.pem"
python main_server.py
```

### 3. Start One or More Clients
```bash
python main_client.py
```
- Switch to **Create Account** to register your first user. Registering as **`admin`** automatically grants Admin moderation privileges.
- On a local network, click **Scan LAN** to find the running server automatically via UDP broadcast.

---

## Configuration (Environment Variables)

| Variable | Default | Description |
| --- | --- | --- |
| `VIBECHAT_HOST` | `127.0.0.1` | Server bind address (`0.0.0.0` for LAN) |
| `VIBECHAT_PORT` | `5000` | TCP/TLS server port |
| `VIBECHAT_DISCOVERY_PORT` | `5001` | UDP LAN auto-discovery port |
| `VIBECHAT_DB_BACKEND` | `mysql` | `mysql` or `sqlite` |
| `VIBECHAT_DB_HOST` | `localhost` | MySQL host |
| `VIBECHAT_DB_PORT` | `3306` | MySQL port |
| `VIBECHAT_DB_USER` | `root` | MySQL username |
| `VIBECHAT_DB_PASSWORD` | *(empty)* | MySQL password |
| `VIBECHAT_DB_NAME` | `chat_app_db` | MySQL database name |
| `VIBECHAT_ADMIN_USERNAME` | `admin` | Default admin username |
| `VIBECHAT_TLS` | `0` | Set to `1` to enable TLS (`VIBECHAT_TLS_CERT`, `VIBECHAT_TLS_KEY`) |

---

## Slash Commands (In-Chat)

| Command | Description |
| --- | --- |
| `/help` | List all available commands |
| `/stats` | Open the Live Network Telemetry tab |
| `/packets` | Open the Live TX/RX Packet Log tab |
| `/theme` | Toggle Light / Dark theme |
| `/join <room>` | Join or create a chat room |
| `/leave <room>` | Leave a non-default chat room |
| `/kick <user>` | *(Admin)* Disconnect an online user |
| `/ban <user> [reason]` | *(Admin)* Permanently ban and disconnect a user |
| `/unban <user>` | *(Admin)* Remove a user's ban |

---

## Running Automated Tests

```bash
python -m unittest discover -s tests -v
```

Covers binary-safe UTF-8 framing, buffer limits, `scrypt` hashing & legacy upgrades, 2048-bit DH E2EE + tamper detection, UDP LAN auto-discovery, persistent history, offline DMs, delivery/read receipts, replies, reactions, file sharing, admin moderation, and Light/Dark UI smoke tests (**14/14 passing**).
