# main_server.py

import sys
from server.server_main import ChatServer


if __name__ == "__main__":
    try:
        server = ChatServer()
    except RuntimeError as exc:
        print(f"[STARTUP ERROR] {exc}")
        sys.exit(1)

    server.start()
