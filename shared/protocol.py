# shared/protocol.py

import json
from datetime import datetime
from shared.config import ENCODING, MAX_BUFFER_SIZE


def current_timestamp():
    return datetime.now().strftime("%H:%M")


def create_packet(
    packet_type,
    sender=None,
    message="",
    target=None,
    room=None,
    extra=None,
):
    packet = {
        "type": packet_type,
        "sender": sender,
        "target": target,
        "room": room,
        "message": message,
        "timestamp": current_timestamp(),
    }

    # Merge additional fields without allowing callers to overwrite core framing keys
    if extra and isinstance(extra, dict):
        for key, value in extra.items():
            if key not in ("type", "timestamp"):
                packet[key] = value

    return packet


def encode_packet(packet):
    return (json.dumps(packet, ensure_ascii=False) + "\n").encode(ENCODING)


def decode_packets(buffer):
    """
    Decode newline-delimited JSON packets from a bytes (preferred) or str buffer.

    Operating on raw bytes avoids UnicodeDecodeError when multi-byte UTF-8
    characters span across TCP recv() chunk boundaries.
    """
    if isinstance(buffer, str):
        raw_buffer = buffer.encode(ENCODING)
        return_str = True
    else:
        raw_buffer = bytes(buffer)
        return_str = False

    if len(raw_buffer) > MAX_BUFFER_SIZE:
        raise ValueError("Incoming buffer exceeded maximum allowed size.")

    lines = raw_buffer.split(b"\n")
    complete_lines = lines[:-1]
    remaining = lines[-1]

    packets = []
    for raw_line in complete_lines:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            text = raw_line.decode(ENCODING)
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                packets.append(parsed)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue

    if return_str:
        return packets, remaining.decode(ENCODING, errors="ignore")
    return packets, remaining
