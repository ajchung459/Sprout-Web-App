import json # JSON : saves Python dictionaries to a text file and loads them back
import os # OS : used to safely replace the presets file
import threading # Threading : the lock below prevents two requests from editing the file at once
from pathlib import Path # Path : builds the location of presets.json

# presets.json is created in the same folder as this file.
PRESETS_FILE = Path(__file__).resolve().parent / "presets.json"

# FastAPI can handle several requests at the same time (in different threads).
# The lock makes sure only one of them reads/writes the file at any moment.
_lock = threading.Lock()

# Every guesture Sprout can recognize.
# "id" is the label produced by get_pose_label() in the sprout_controller.py.
# "label" is the friendly name shown in the dropdown.
GESTURES = [
    {"id": "left_hand_up", "label": "Left hand up"}, 
    {"id": "right_hand_up", "label": "Right hand up"}, 
]

def _read_all():
    """
    Loads every saved preset from the file
    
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
    
    Parameters: preset : dict -- Must contain name, words (list), gestures (list), speed, duration.
    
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

    return True