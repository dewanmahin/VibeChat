# client/controllers/chat_controller.py


class ChatController:
    def __init__(self, chat_window, network_client):
        self.chat_window = chat_window
        self.network_client = network_client

    def send_message(self, target_mode, target_name, message, reply_to=None):
        cleaned = message.strip()
        if not cleaned:
            return False

        if cleaned.startswith("/"):
            return self._handle_command(cleaned)

        if target_mode == "public":
            return self.network_client.send_public(cleaned, reply_to=reply_to)

        if target_mode == "room":
            if target_name:
                return self.network_client.send_room_message(
                    target_name, cleaned, reply_to=reply_to
                )
            self.chat_window.show_error("Please select or join a room first.")
            return False

        if target_mode == "private":
            if target_name:
                return self.network_client.send_private(
                    target_name, cleaned, reply_to=reply_to
                )
            self.chat_window.show_error("Please select a user first.")
            return False

        return False

    def send_file(self, target_mode, target_name, file_path, caption=""):
        if target_mode == "public":
            return self.network_client.send_file("public", file_path, caption=caption)
        if target_mode == "room":
            if not target_name:
                self.chat_window.show_error("Please select a room first.")
                return False
            return self.network_client.send_file(
                "room", file_path, caption=caption, room=target_name
            )
        if target_mode == "private":
            if not target_name:
                self.chat_window.show_error("Please select a user first.")
                return False
            return self.network_client.send_file(
                "private", file_path, caption=caption, target=target_name
            )
        return False

    def join_room(self, room_name):
        cleaned = (room_name or "").strip()
        if not cleaned:
            return False
        return self.network_client.join_room(cleaned)

    def leave_room(self, room_name):
        cleaned = (room_name or "").strip()
        if not cleaned:
            return False
        return self.network_client.leave_room(cleaned)

    def _handle_command(self, text):
        parts = text.split(" ", 2)
        cmd = parts[0].lower()

        if cmd == "/help":
            self.chat_window.add_notice_to_active(
                "Commands: /join <room>, /leave <room>, /stats, /packets, /theme, "
                "/kick <user>, /ban <user> [reason], /unban <user>"
            )
            return True

        if cmd == "/stats":
            self.chat_window.show_network_inspector(tab_index=0)
            return True

        if cmd == "/packets":
            self.chat_window.show_network_inspector(tab_index=1)
            return True

        if cmd == "/theme":
            self.chat_window.toggle_theme()
            return True

        if cmd == "/join":
            if len(parts) < 2 or not parts[1].strip():
                self.chat_window.add_notice_to_active("Usage: /join <room_name>")
                return False
            room_name = text.split(" ", 1)[1].strip()
            return self.network_client.join_room(room_name)

        if cmd == "/leave":
            if len(parts) < 2 or not parts[1].strip():
                self.chat_window.add_notice_to_active("Usage: /leave <room_name>")
                return False
            room_name = text.split(" ", 1)[1].strip()
            return self.network_client.leave_room(room_name)

        if cmd == "/kick":
            if len(parts) < 2 or not parts[1].strip():
                self.chat_window.add_notice_to_active("Usage: /kick <username>")
                return False
            return self.network_client.send_kick(parts[1].strip())

        if cmd == "/ban":
            if len(parts) < 2 or not parts[1].strip():
                self.chat_window.add_notice_to_active("Usage: /ban <username> [reason]")
                return False
            reason = parts[2].strip() if len(parts) > 2 else "No reason provided"
            return self.network_client.send_ban(parts[1].strip(), reason)

        if cmd == "/unban":
            if len(parts) < 2 or not parts[1].strip():
                self.chat_window.add_notice_to_active("Usage: /unban <username>")
                return False
            return self.network_client.send_unban(parts[1].strip())

        self.chat_window.add_notice_to_active(
            f"Unknown command '{cmd}'. Type /help for available commands."
        )
        return False
