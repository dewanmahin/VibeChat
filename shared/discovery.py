# shared/discovery.py
"""
UDP Broadcast LAN Auto-Discovery for VibeChat.

Server binds a lightweight UDP responder on DISCOVERY_PORT (default 5001).
Clients broadcast a discovery probe over the local subnet (and loopback) to
automatically find running VibeChat servers without typing IP addresses.
"""

import json
import socket
import threading
import time

from shared.config import DISCOVERY_PORT

PROBE_PAYLOAD = b"VIBECHAT_DISCOVER_V1"


def get_local_lan_ip():
    """Best-effort detection of the primary non-loopback LAN IPv4 address."""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            ip = probe.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        finally:
            probe.close()
    except OSError:
        pass
    return "127.0.0.1"


class DiscoveryServer:
    """UDP responder advertising a running VibeChat TCP/TLS server on the LAN."""

    def __init__(
        self,
        tcp_host,
        tcp_port,
        tls_enabled=False,
        discovery_port=DISCOVERY_PORT,
        server_name=None,
    ):
        self.tcp_host = tcp_host
        self.tcp_port = tcp_port
        self.tls_enabled = bool(tls_enabled)
        self.discovery_port = discovery_port
        self.server_name = server_name or f"VibeChat ({socket.gethostname()})"
        self._running = False
        self._sock = None
        self._thread = None

    def start(self):
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self._sock.bind(("", self.discovery_port))
            self._sock.settimeout(0.5)
        except OSError as exc:
            print(f"[DISCOVERY WARNING] Could not bind UDP port {self.discovery_port}: {exc}")
            if self._sock:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None
            return False

        self._running = True
        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()
        print(f"[DISCOVERY] UDP LAN auto-discovery active on port {self.discovery_port}")
        return True

    def _serve_loop(self):
        while self._running and self._sock:
            try:
                data, addr = self._sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break

            if data.strip() != PROBE_PAYLOAD:
                continue

            advertised_host = (
                get_local_lan_ip()
                if self.tcp_host in ("0.0.0.0", "")
                else self.tcp_host
            )
            reply = {
                "service": "VibeChat",
                "name": self.server_name,
                "host": advertised_host,
                "port": self.tcp_port,
                "tls": self.tls_enabled,
            }
            try:
                self._sock.sendto(json.dumps(reply).encode("utf-8"), addr)
            except OSError:
                pass

    def stop(self):
        self._running = False
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


def discover_lan_servers(timeout=1.2, discovery_port=DISCOVERY_PORT):
    """Broadcast a UDP probe and return discovered VibeChat servers."""
    found = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.2)

        start_ts = time.perf_counter()
        # Probe both subnet broadcast and localhost for single-machine demos
        for target in ("255.255.255.255", "127.0.0.1"):
            try:
                sock.sendto(PROBE_PAYLOAD, (target, discovery_port))
            except OSError:
                pass

        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            try:
                data, sender_addr = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                payload = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue

            if payload.get("service") != "VibeChat":
                continue

            host = payload.get("host") or sender_addr[0]
            port = int(payload.get("port", 5000))
            key = (host, port)
            if key not in found:
                rtt_ms = round((time.perf_counter() - start_ts) * 1000.0, 1)
                found[key] = {
                    "name": payload.get("name", "VibeChat Server"),
                    "host": host,
                    "port": port,
                    "tls": bool(payload.get("tls", False)),
                    "rtt_ms": rtt_ms,
                }
    finally:
        sock.close()

    return sorted(found.values(), key=lambda item: (item["rtt_ms"], item["host"]))
