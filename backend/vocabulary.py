import re # Regular expressions: checks that a word only contains allowed characters
import threading # Threading: the lock below prevents two requests from loading the model at once
from vosk import Model # Model: the speed recognition model, which knows its own vocabulary

# Letters, apostrophes, and spaces only. Vosk's dictionary spells numbers out.
# so digits and symbols (including "[unk]") can never be recognized.
ALLOWED_TEXT = re.compile(r"^[a-z' ]+$")

_lock = threading.Lock()
_model = None # The loaded model, or None if it could not be loaded
_loaded = False # True once we have tried loading, so the model is only loaded once

def _get_model(model_path):
    """
    Loads the Vosk model the first time it is needed, then reuses it.
    The first call takes a second or two. Later calls are instant.

    Returns: Model or None -- The model, or None if it could not be loaded or 
    this version of Vosk cannot look up words. In that case, words are not checked.
    """
    global _model, _loaded

    with _lock:
        if _loaded:
            return _model

        try:
            model = Model(str(model_path))

            # Older versions of the vosk package cannot look up words.
            if not hasattr(model, "vosk_model_find_word"):
                print("WARNING: This version of vosk cannot check words. Run: pip install --upgrade vosk")
            else:
                _model = model
        except Exception as error:
            print(f"WARNING: Could not load the Vosk model at {model_path}: {error}. Words will not be checked.")

        _loaded = True
        return _model

def find_unknown_words(words, model_path):
    """
    Finds the words (or phrases) that the speech recognizer cannot understand.

    Parameters:
    words (list of str) -- Cleaned words, e.g. ["hello", "good morning"].
    model_path (path) -- The Vosk model folder.

    Returns: list or None -- The words that are not recognizable (empty if all are fine),
    or None if the model could not be used and nothing was checked.
    """

    model = _get_model(model_path)

    if model is None:
        return None

    unknown = []

    for word in words:
        # Every part of a phrase must be in the model's vocabulary.
        # vosk_model_find_word returns -1 when the word is not found.
        parts = word.split()

        if not ALLOWED_TEXT.match(word) or not all(model.vosk_model_find_word(part) > 0 for part in parts):
            unknown.append(word)

    return unknown