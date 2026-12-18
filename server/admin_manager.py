# server/admin_manager.py

import socket
import time

from shared.protocol import create_packet


class AdminManager:
    """Handles administrative moderation actions (kick, ban, unban)."""

    def __init__(self, server, database):
        self.server = server
        self.db = database

    def _notify_and_disconnect(self, target_socket, packet_type, message):
        self.server.send_packet(
            target_socket,
            create_packet(packet_type, sender="server", message=message),
        )
        try:
            target_socket.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        time.sleep(0.05)
        self.server.remove_client(target_socket)

    def kick_user(self, admin_username, target_username):
        if not self.db.is_admin(admin_username):
            return False, "Permission denied: you are not an admin."

        if admin_username == target_username:
            return False, "You cannot kick yourself."

        target_socket = self.server.get_client_socket(target_username)
        if not target_socket:
            return False, f"User '{target_username}' is not online."

        self._notify_and_disconnect(
            target_socket,
            "kicked",
            f"You have been kicked by {admin_username}.",
        )
        return True, f"{target_username} has been kicked."

    def ban_user(self, admin_username, target_username, reason="No reason provided"):
        if not self.db.is_admin(admin_username):
            return False, "Permission denied: you are not an admin."

        if admin_username == target_username:
            return False, "You cannot ban yourself."

        if not self.db.get_user(target_username):
            return False, f"User '{target_username}' does not exist."

        if self.db.is_admin(target_username):
            return False, "You cannot ban another admin."

        if self.db.is_user_banned(target_username):
            return False, f"User '{target_username}' is already banned."

        clean_reason = (reason or "No reason provided").strip()
        if not self.db.ban_user(target_username, admin_username, clean_reason):
            return False, f"Failed to ban '{target_username}'."

        target_socket = self.server.get_client_socket(target_username)
        if target_socket:
            self._notify_and_disconnect(
                target_socket,
                "banned",
                f"You have been banned by {admin_username}. Reason: {clean_reason}",
            )
            return True, f"{target_username} has been banned and disconnected."

        return True, f"{target_username} has been banned."

    def unban_user(self, admin_username, target_username):
        if not self.db.is_admin(admin_username):
            return False, "Permission denied: you are not an admin."

        if not self.db.is_user_banned(target_username):
            return False, f"User '{target_username}' is not banned."

        if self.db.unban_user(target_username):
            return True, f"{target_username} has been unbanned."
        return False, f"Failed to unban '{target_username}'."
