import json # JSON : saves Python dictionaries to a text file and loads them back
import os # OS : used to safely replace the presets file
import threading # Threading : the lock below prevents two requests from editing the file at once
from pathlib import Path # Path : builds the location of presets.json

# presets.json is created in the same folder as this file.
PRESETS_FILE = Path(__file__).resolve().parent / "presets.json"

# Created after the starter preset is added the first time, so that a preset
# the user deletes is never added back.
SEEDED_MARKER = Path(__file__).resolve().parent / ".presets_seeded"

# FastAPI can handle several requests at the same time (in different threads).
# The lock makes sure only one of them reads/writes the file at any moment.
_lock = threading.Lock()

# Goes up by one every time a preset is saved or deleted.
# The controller compares it to know when its vocabulary is out of date.
_version = 0

def _bump_version():
    """
    Records that the presets changed. Called while holding the lock.
    """
    global _version
    _version += 1

# Every guesture Sprout can recognize.
# "id" is the label produced by get_pose_label() in the sprout_controller.py.
# "label" is the friendly name shown in the dropdown.
GESTURES = [
    {"id": "left_hand_up", "label": "Left hand up"}, 
    {"id": "right_hand_up", "label": "Right hand up"}, 
]

def _read_all():
    """
    Loads every saved preset from the file.
    
    Returns: dict -- {preset name: preset dictionary}. Empty if the file does not exist yet.
    """
    if not PRESETS_FILE.exists():
        return {}

    try:
        with open(PRESETS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (json.JSONDecodeError, OSError):
        # Unreadable file: behave as if there are no presets rather than crashing.
        return {}
    
    return data if isinstance(data, dict) else {}

def _write_all(data):
    """
    Saves every preset to the file.

    Writes to a temporary file first, then swaps it in. 
    If the program stops halfway through writing, the old presets.json is still intact.
    """
    temp_file = PRESETS_FILE.with_suffix(".tmp")

    with open(temp_file, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)

    os.replace(temp_file, PRESETS_FILE)

def list_presets():
    """
    Returns all presets as a list, sorted by name.
    """
    with _lock:
        data = _read_all()

    return sorted(data.values(), key=lambda preset: preset["name"].lower())

def save_preset(preset):
    """
    Creates a preset, or updates it if one with the same name already exists.
    
    A word or gesture can only belong to one prest. If a different preset 
    already uses any of this preset's words or gestures, a ValueError is 
    raised instead of overwriting anything.
    
    Parameters: preset (dict) -- Must contain name, words (list), gestures (list), amplitude, duration.
    
    Returns: dict -- The preset that was stored.
    """
    with _lock:
        data = _read_all()

        for other_name, other in data.items():
            if other_name == preset["name"]:
                continue # Updating a preset may keep its own words and gestures

            # Finds the items that appear in both sets
            shared_words = set(other.get("words", [])) & set(preset["words"])
            shared_gestures = set(other.get("gestures", [])) & set(preset["gestures"])

            if shared_words or shared_gestures:
                shared = sorted(shared_words | shared_gestures)
                raise ValueError(f'The preset "{other_name}" already uses: ' + ", ".join(shared))

        data[preset["name"]] = preset
        _write_all(data)
        _bump_version()

    return preset

def delete_preset(name):
    """
    Deletes a preset by name.
    
    Returns: bool -- True if the preset existed and was deleted, False if it was not found.
    """
    with _lock:
        data = _read_all()

        if name not in data:
            return False

        del data[name]
        _write_all(data)
        _bump_version()

    return True

def get_version():
    """
    Returns the current preset version number
    """
    return _version

def all_words():
    """
    Returns every word or phrase used by any preset (no repeats).
    The controller adds these to the speech recognizer's vocabulary.
    """
    with _lock:
        data = _read_all()

    words = []

    for preset in data.values():
        for word in preset.get("words", []):
            if word not in words:
                words.append(word)

    return words

def find_by_gesture(gesture):
    """
    Returns the preset triggered by this gesture id (e.g. "left_hand_up), 
    or None if no preset uses it.
    """
    with _lock:
        data = _read_all()

    for preset in data.values():
        if gesture in preset.get("gestures", []):
            return preset

    return None

def find_by_text(text):
    """
    Returns the preset whose word or phrase appears in the recognized speech, 
    or None. If several match, the longest word wins.

    Matches whole words only: "hi" matches "hi there" but not "this".
    """
    with _lock:
        data = _read_all()

    padded = f" {text} " # Spaces on both sides make whole-word matching possible
    best_preset = None
    best_length = 0

    for preset in data.values():
        for word in preset.get("words", []):
            if f" {word} " in padded and len(word) > best_length:
                best_preset = preset
                best_length = len(word)

    return best_preset

# Presets created the first time Sprout runs.
DEFAULT_PRESETS = [
    {"name": "greet", "words": ["greet"], "gestures": [], "amplitude": 5, "duration": 5}
]

def seed_defaults():
    """
    Adds the starter presets the first time this runs, then never again.
    If the user later edits or deletes them, that is respected.
    A starter is skipped if a preset with its name or one of its words already exists.
    To get the starters back, delete the file backend/.presets_seeded and restart.
    """
    if SEEDED_MARKER.exists():
        return

    with _lock:
        data = _read_all()
        used_words = {word for preset in data.values() for word in preset.get("words", [])}

        for default in DEFAULT_PRESETS:
            if default["name"] in data or used_words & set(default["words"]):
                continue

            data[default["name"]] = dict(default) # dict() makes a copy
            used_words.update(default["words"])

        _write_all(data)
        _bump_version()

    SEEDED_MARKER.write_text("seeded")