# client/preferences.py

import json
import os

PREFS_PATH = os.path.join(os.path.expanduser("~"), ".vibechat_prefs.json")


def load_preferences():
    defaults = {"theme": "light"}
    if not os.path.exists(PREFS_PATH):
        return defaults
    try:
        with open(PREFS_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            defaults.update(data)
    except Exception:
        pass
    return defaults


def save_preferences(prefs):
    try:
        with open(PREFS_PATH, "w", encoding="utf-8") as handle:
            json.dump(prefs, handle, indent=2)
    except OSError:
        pass


def load_theme_stylesheet(theme_name="light"):
    styles_dir = os.path.join(
        os.path.dirname(__file__),
        "ui",
        "assets",
        "styles",
    )
    filename = "theme_dark.qss" if theme_name == "dark" else "theme.qss"
    theme_path = os.path.join(styles_dir, filename)
    if os.path.exists(theme_path):
        with open(theme_path, "r", encoding="utf-8") as handle:
            return handle.read()
    return ""


def apply_theme(app, theme_name):
    qss = load_theme_stylesheet(theme_name)
    if app is not None and qss:
        app.setStyleSheet(qss)
    prefs = load_preferences()
    prefs["theme"] = theme_name
    save_preferences(prefs)
    return theme_name
