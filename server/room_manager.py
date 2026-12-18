# server/room_manager.py

import re
import threading

from shared.config import DEFAULT_ROOM

ROOM_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,31}$")


class RoomManager:
    """Thread-safe manager for chat rooms and room membership."""

    def __init__(self):
        self.lock = threading.Lock()
        self.rooms = {
            DEFAULT_ROOM: set(),
        }

    @staticmethod
    def validate_room_name(room_name):
        if not room_name or not isinstance(room_name, str):
            return False, "Room name cannot be empty."
        cleaned = room_name.strip()
        if not ROOM_NAME_PATTERN.match(cleaned):
            return (
                False,
                "Room name must be 1-32 characters (letters, numbers, spaces, '-' or '_').",
            )
        return True, cleaned

    def create_room_if_not_exists(self, room_name):
        with self.lock:
            if room_name not in self.rooms:
                self.rooms[room_name] = set()

    def add_user_to_room(self, username, room_name):
        with self.lock:
            if room_name not in self.rooms:
                self.rooms[room_name] = set()
            self.rooms[room_name].add(username)

    def remove_user_from_room(self, username, room_name):
        with self.lock:
            if room_name in self.rooms:
                self.rooms[room_name].discard(username)

    def remove_user_from_all_rooms(self, username):
        with self.lock:
            for room_users in self.rooms.values():
                room_users.discard(username)

    def get_users_in_room(self, room_name):
        with self.lock:
            return sorted(self.rooms.get(room_name, set()))

    def get_user_rooms(self, username):
        with self.lock:
            return sorted(
                room for room, members in self.rooms.items() if username in members
            )

    def get_all_rooms(self):
        with self.lock:
            return sorted(self.rooms.keys())

    def is_user_in_room(self, username, room_name):
        with self.lock:
            return username in self.rooms.get(room_name, set())
