# test_client_step1.py - Interactive CLI client for VibeChat

import getpass
import socket
import threading

from shared.config import BUFFER_SIZE, HOST, PORT
from shared.protocol import create_packet, decode_packets, encode_packet


def receive_messages(sock):
    raw_buffer = b""

    while True:
        try:
            data = sock.recv(BUFFER_SIZE)
            if not data:
                print("\n[INFO] Disconnected from server.")
                break

            raw_buffer += data
            packets, raw_buffer = decode_packets(raw_buffer)

            for packet in packets:
                packet_type = packet.get("type")

                if packet_type == "public_message":
                    print(
                        f"\n[{packet.get('timestamp')}] [PUBLIC] "
                        f"{packet.get('sender')}: {packet.get('message')}"
                    )
                elif packet_type == "private_message":
                    print(
                        f"\n[{packet.get('timestamp')}] [PRIVATE] "
                        f"{packet.get('sender')} -> {packet.get('target')}: "
                        f"{packet.get('message')}"
                    )
                elif packet_type == "room_message":
                    print(
                        f"\n[{packet.get('timestamp')}] [#{packet.get('room')}] "
                        f"{packet.get('sender')}: {packet.get('message')}"
                    )
                elif packet_type in ("join_notice", "leave_notice", "room_notice"):
                    print(f"\n[NOTICE] {packet.get('message')}")
                elif packet_type == "user_list":
                    print(f"\n[USERS] {packet.get('users', [])}")
                elif packet_type == "room_list":
                    print(f"\n[ROOMS] {packet.get('rooms', [])}")
                elif packet_type == "room_joined":
                    print(f"\n[ROOM JOINED] {packet.get('message')}")
                elif packet_type == "login_success":
                    print(
                        f"\n[SUCCESS] {packet.get('message')} "
                        f"| Online: {packet.get('users', [])} "
                        f"| Rooms: {packet.get('rooms', [])}"
                    )
                elif packet_type == "login_failed":
                    print(f"\n[LOGIN FAILED] {packet.get('message')}")
                elif packet_type in ("kicked", "banned"):
                    print(f"\n[MODERATION] {packet.get('message')}")
                    return
                elif packet_type == "error":
                    print(f"\n[ERROR] {packet.get('message')}")
                elif packet_type == "admin_response":
                    print(f"\n[ADMIN] {packet.get('message')}")
                else:
                    print(f"\n[RECEIVED] {packet}")

        except Exception as error:
            print(f"\n[RECEIVE ERROR] {error}")
            break


def show_help():
    print("\nAvailable commands:")
    print("  /all <message>")
    print("  /pm <username> <message>")
    print("  /join <roomname>")
    print("  /room <roomname> <message>")
    print("  /kick <username>")
    print("  /ban <username> [reason]")
    print("  /unban <username>")
    print("  /quit\n")


def main():
    mode = input("Mode ([login]/register): ").strip().lower() or "login"
    if mode not in ("login", "register"):
        print("Invalid mode. Choose 'login' or 'register'.")
        return

    username = input("Username: ").strip()
    if not username:
        print("Username cannot be empty.")
        return

    password = getpass.getpass("Password: ")
    if not password:
        print("Password cannot be empty.")
        return

    client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client_socket.connect((HOST, PORT))

    auth_packet = create_packet(
        packet_type=mode,
        sender=username,
        extra={"password": password},
    )
    client_socket.sendall(encode_packet(auth_packet))

    threading.Thread(target=receive_messages, args=(client_socket,), daemon=True).start()
    show_help()

    while True:
        try:
            user_input = input("> ").strip()
            if not user_input:
                continue

            if user_input.lower() == "/quit":
                client_socket.sendall(encode_packet(create_packet("logout", sender=username)))
                break

            elif user_input.startswith("/all "):
                message = user_input[5:].strip()
                packet = create_packet("public_message", sender=username, message=message)
                client_socket.sendall(encode_packet(packet))

            elif user_input.startswith("/pm "):
                parts = user_input.split(" ", 2)
                if len(parts) < 3:
                    print("Usage: /pm username message")
                    continue
                packet = create_packet(
                    "private_message",
                    sender=username,
                    target=parts[1].strip(),
                    message=parts[2].strip(),
                )
                client_socket.sendall(encode_packet(packet))

            elif user_input.startswith("/join "):
                room_name = user_input.split(" ", 1)[1].strip()
                packet = create_packet("join_room", sender=username, room=room_name)
                client_socket.sendall(encode_packet(packet))

            elif user_input.startswith("/room "):
                parts = user_input.split(" ", 2)
                if len(parts) < 3:
                    print("Usage: /room roomname message")
                    continue
                packet = create_packet(
                    "room_message",
                    sender=username,
                    room=parts[1].strip(),
                    message=parts[2].strip(),
                )
                client_socket.sendall(encode_packet(packet))

            elif user_input.startswith("/kick "):
                target = user_input.split(" ", 1)[1].strip()
                packet = create_packet("kick", sender=username, target=target)
                client_socket.sendall(encode_packet(packet))

            elif user_input.startswith("/ban "):
                parts = user_input.split(" ", 2)
                target = parts[1].strip()
                reason = parts[2].strip() if len(parts) > 2 else "No reason provided"
                packet = create_packet("ban", sender=username, target=target, message=reason)
                client_socket.sendall(encode_packet(packet))

            elif user_input.startswith("/unban "):
                target = user_input.split(" ", 1)[1].strip()
                packet = create_packet("unban", sender=username, target=target)
                client_socket.sendall(encode_packet(packet))

            else:
                print("Unknown command.")
                show_help()

        except KeyboardInterrupt:
            print("\n[INFO] Client closed by user.")
            break
        except Exception as error:
            print(f"[SEND ERROR] {error}")
            break

    client_socket.close()


if __name__ == "__main__":
    main()
