import "./App.css";
import { useEffect, useRef, useState } from "react";

// Maps the sprite names reported by Python to the corresponding
// image and animation files stored in public/sprites.
//
// Animated WebP files are displayed using the same img element
// as static PNG files. The browser handles animation playback.
const SPROUT_SPRITES = {
  idle: "/sprites/sprout_idled.png",
  greeting: "/sprites/sprout_greet.webp",
  extend: "/sprites/sprout_extend.png"
};

function App() {
  // Stores the latest status received from Python.

  // sproutStatus contains the current status.
  // setSproutStatus updates it and causes React to render the new information.
  const [sproutStatus, setSproutStatus] = useState({
    mode: "IDLE",
    person_present: false,
    camera_active: false,
    connected: false,
    running: false,
    error: null,
    pose: "hands_down",  // Most recent stable gesture
    last_heard_text: "", // Most recent recognized speech
    action_active: false, // Whether Sprout is performing a preset action
    sprite: "idle" // The sprite currently displayed in the interface
  });

  // Stores activity messages received from Python.
  const [logs, setLogs] = useState([]);

  // Stores any error encountered while communicating with the backend.
  const [connectionError, setConnectionError] = useState("");

  // Stores a reference to the log container so we can control its scroll position - does not trigger React re-render.
  const logContainerRef = useRef(null);

  // Tracks the newest log entry to avoid scrolling on every status update - persists between renders
  const latestLogRef = useRef(null);

  // ----- Preset form -----

  // Presets saved in the backend (fills the saved presets dropdown).
  const [presets, setPresets] = useState([]);

  // Gestures Sprout can recognize, as {id, label} (fills the gestures dropdown).
  const [gestureOptions, setGestureOptions] = useState([]);

  // Name of the preset chosen in the saved presets dropdown. "" means a new, unsaved preset.
  const [selectedPresetName, setSelectedPresetName] = useState("");

  // Current contents of the form fields.
  const [presetName, setPresetName] = useState("");
  const [vocabularyText, setVocabularyText] = useState(""); // Raw text such as "hello", "hi"
  const [selectedGestures, setSelectedGestures] = useState([]); // Gesture ids such as "left_hand_up"
  const [amplitude, setAmplitude] = useState(5);
  const [duration, setDuration] = useState(5);

  // Message shown under the Save button: {text, kind} where kind is "error" or "success"
  const [formMessage, setFormMessage] = useState(null);

  // Preloads all Sprout sprites when the page first loads.
  // This allows React to switch between images without waiting for them to load
  // for the first time when Sprout changes its behavior.
  useEffect(() => {
    Object.values(SPROUT_SPRITES).forEach(src => {
      const image = new Image();
      image.src = src;
    });
  }, []);

  useEffect(() => {
    let active = true; // Prevents requests from updating state after cleanup.

    // Retrieves the latest detection and mode information from Python.
    function updateStatus() {
      // Vite forwards /status to the Python FastAPI server.
      fetch("/status")
        .then(response => {
          if (!response.ok) {
            throw new Error("Failed to fetch status");
          }

          return response.json();
        })
        .then(data => {
          if (!active) return;

          setSproutStatus(data); // Updates the displayed status using the information from Python.
          setConnectionError("");
        })
        .catch(error => {
          if (!active) return;

          console.error(error);
          setConnectionError("Cannot connect to the backend.");

          // Avoid displaying old detection information when the server is unavailable.
          // previous contains the most recent value of sproutStatus.
          setSproutStatus(previous => ({
            ...previous,
            person_present: false,
            camera_active: false,
            connected: false,
            running: false,
            action_active: false,
            sprite: "idle" // Return to the default sprite if the backend disconnects.
          }));
        });
    }

    // Retrieves the latest messages recorded by the Python controller.
    function updateLogs() {
      fetch("/logs")
        .then(response => {
          if (!response.ok) {
            throw new Error("Failed to fetch logs");
          }

          return response.json();
        })
        .then(data => {
          if (active) {
            // If not valid Array, use an empty array to prevent errors when displaying logs.
            setLogs(Array.isArray(data.logs) ? data.logs : []);
          }
        })
        .catch(error => console.error(error));
    }

    // Check immediately when the page loads.
    updateStatus();
    updateLogs();

    // Repeat the requests every second.
    // setInterval repeatedly calls the supplied function after the specified delay.
    const interval = setInterval(() => {
      updateStatus();
      updateLogs();
    }, 1000);

    // Stop polling when React removes the component.
    // Prevents unnecessary requests after the component is no longer displayed.
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, []);

  // Automatically scrolls to the newest message when the log changes.
  // [logs] means this effect runs whenever the logs state is updated.
  useEffect(() => {
    if (logs.length === 0) {
      latestLogRef.current = null;
      return;
    }

    // Python returns newest messages first, so index 0 is the newest entry.
    const newestEntry = logs[0];

    // Uses the timestamp and message to identify the newest log entry.
    const newestLogKey = `${newestEntry.time}-${newestEntry.message}`;

    // Do nothing if the newest log entry has not changed.
    if (latestLogRef.current === newestLogKey) {
      return;
    }

    latestLogRef.current = newestLogKey;

    // scrollHeight is the total height of all log entries, including hidden ones.
    // Setting scrollTop to scrollHeight moves the visible area to the bottom.
    if (logContainerRef.current) {
      logContainerRef.current.scrollTop =
        logContainerRef.current.scrollHeight;
    }
  }, [logs]);

  // Called when a mode button is clicked.
  // "mode" is the name of the selected mode (e.g. "Breathing")
  function changeMode(mode) {
    // Send an HTTP POST request to the Python backend.
    //
    // ${mode} inserts the selected mode into the URL.
    // For example, if mode = "Breathing":
    // /mode/${mode} becomes /mode/Breathing
    //
    // Vite forwards this request to the Python server (Uvicorn) through the proxy in vite.config.js.
    fetch(`/mode/${mode}`, {
      method: "POST"
    })
      // Check for an HTTP error before reading the JSON response.
      .then(response => {
        if (!response.ok) {
          throw new Error(`Failed to change mode: ${response.status}`);
        }

        return response.json();
      })

      // Print the response in the BROWSER console.
      // The response confirms that the mode change was queued.
      .then(data => console.log(data))

      .catch(error => {
        console.error(error);
        setConnectionError(error.message);
      });
  }

  // ----- Preset form functions -----

  // Fetches the saved presets and the recognized gestures once, when the page loads.
  useEffect(() => {
    loadPresets();

    fetch("/gestures")
      .then(response => {
        if (!response.ok) {
          throw new Error("Failed to load gestures");
        }

        return response.json();
      })
      .then(data => {
        setGestureOptions(Array.isArray(data.gestures) ? data.gestures : []);
      })
      .catch(error => console.error(error));
  }, []);

  // Fetches every saved preset from Python and stores it in state.
  function loadPresets() {
    return fetch("/presets")
      .then(response => {
        if (!response.ok) {
          throw new Error("Failed to load presets")
        }

        return response.json();
      })
      .then(data => {
        setPresets(Array.isArray(data.presets) ? data.presets : []);
      })
      .catch(error => {
        console.error(error);
        setFormMessage({text: "Could not load saved presets.", kind: "error"});
      });
  }

  // Turns the vocabulary text into a list of words.
  // "hello", "hi", "hey" -> ["hello", "hi", "hey"]
  function parseVocabulary(text) {
    // Finds every piece of text between a pair of quotes.
    // Straight quotes " and curly quotes “ ” are both accepted.
    const quoted = [...text.matchAll(/\["“”]([^"“”]+)["“”]/g)].map(match => match[1].trim());

    // If the user typed no quotes at all, split on commas instead.
    const words = quoted.length > 0 ? quoted : text.split(",").map(word => word.trim());

    return words.filter(word => word !== "");
  }

  // The reverse: turns a list of words into text for the vocabulary box.
  // ["hello", "hi", "hey"] -> "hello", "hi", "hey"
  function formatVocabulary(words) {
    return words.map(word => `"${word}"`).join(", ");
  }

  // Empties the form so a new preset can be created.
  function clearForm() {
    setSelectedPresetName("");
    setPresetName("");
    setVocabularyText("");
    setSelectedGestures([]);
    setAmplitude(5);
    setDuration(5);
  }

  // Called when the Saved presets dropdown changes.
  // Loads the chosen preset into the form, or clears the form for "".
  function selectPreset(name) {
    setFormMessage(null);

    const preset = presets.find(item => item.name === name);

    if (!preset) {
      clearForm();
      return;
    }

    setSelectedPresetName(preset.name);
    setPresetName(preset.name);
    setVocabularyText(formatVocabulary(preset.words));
    setSelectedGestures(preset.gestures);
    setAmplitude(preset.amplitude);
    setDuration(preset.duration);
  }

  // Checks or unchecks one gesture in the multi-select.
  function toggleGesture(gestureId) {
    setSelectedGestures(previous =>
      previous.includes(gestureId)
        ? previous.filter(id => id !== gestureId) // Remove it
        : [...previous, gestureId] // Add it
    );
  }

  // Turns an error response from Python into a readable sentence.
  function describeError(data, status) {
    if (typeof data.detail === "string") {
      return data.detail; // Error messages written in main.py
    }

    if (Array.isArray(data.detail)) {
      return "Some of the values are not valid."; // Automatic FastAPI validation errors (422)
    }

    return `Request failed (error ${status}).`;
  }

  // Called when the save button is clicked: sends the form to Python.
  function savePreset() {
    const name = presetName.trim();
    const words = parseVocabulary(vocabularyText);

    if(!name) {
      setFormMessage({text: "Give the preset a name.", kind: "error"});
      return;
    }

    if(words.length === 0 && selectedGestures.length === 0) {
      setFormMessage({text: "Add at least one word or gesture.", kind: "error"});
      return;
    }

    fetch("/presets", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        name,
        words,
        gestures: selectedGestures,
        amplitude,
        duration
      })
    })
      .then(async response => {
        // The reply is JSON whether it worked or not.
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          throw new Error(describeError(data, response.status));
        }

        return data;
      })
      .then(data => {
        // Show exactly what Python stored (words are lowercased and cleaned up there).
        setSelectedPresetName(data.preset.name);
        setPresetName(data.preset.name);
        setVocabularyText(formatVocabulary(data.preset.words));
        setSelectedGestures(data.preset.gestures);
        setFormMessage({text: `Saved "${data.preset.name}".`, kind: "success"});

        return loadPresets(); // Refresh the dropdown
      })
      .catch(error => {
        console.error(error);
        setFormMessage({text: error.message, kind: "error"});
      });
  }

  // Called when Preview is clicked: runs the motion with the current slider values.
  // Nothing is saved.
  function previewPreset() {
    setFormMessage(null);

    fetch("/preview", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({amplitude, duration})
    })
      .then(async response => {
        // The reply is JSON whether it worked or not.
        const data = await response.json().catch(() =>({}));

        if (!response.ok) {
          throw new Error(describeError(data, response.status));
        }

        return data;
      })
      .then(() => {
        setFormMessage({
          text: `Previewing with amplitude ${amplitude} and duration ${duration}.`,
          kind: "success"
        });
      })
      .catch(error => {
        console.error(error);
        setFormMessage({text: error.message, kind: "error"});
      });
  }

  // Called when Stop is clicked: Sprout deflates and any motion in progress is cancelled.
  function stopSprout() {
    setFormMessage(null);

    fetch("/stop", {method: "POST"})
      .then(async response => {
        const data = await response.json().catch(() => ({}));

        if(!response.ok) {
          throw new Error(describeError(data, response.status));
        }

        return data;
      })
      .then(() => {
        setFormMessage({text: "Stopping Sprout.", kind: "success"});
      })
      .catch(error => {
        console.error(error);
        setFormMessage({text: error.message, kind: "error"});
      });
  }

  // Called when Delete is clicked: deletes the preset chosen in the Saved presets dropdown.
  function deletePreset() {
    if(!selectedPresetName) {
      return; // Nothing is selected. The button is disabled, but check anyway.
    }

    // Deleting can't be undone, so ask first.
    if (!window.confirm(`Delete the preset "${selectedPresetName}"?`)) {
      return;
    }

    const name = selectedPresetName;
    setFormMessage(null);

    // encodeURIComponent makes names with spaces or symbols safe to put in the URL.
    fetch(`/presets/${encodeURIComponent(name)}`, {method: "DELETE"})
      .then(async response => {
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          throw new Error(describeError(data, response.status));
        }

        return data;
      })
      .then(() => {
        clearForm();
        setFormMessage({text: `Deleted "${name}".`, kind: "success"});

        return loadPresets(); // Refresh the dropdown
      })
      .catch(error => {
        console.error(error);
        setFormMessage({text: error.message, kind: "error"});
        loadPresets(); // The preset may already be gone, so refresh the list either way
      });
  }

  // Stores the current mode reported by the Python backend.
  // Used to highlight the corresponding mode button.
  const selectedMode = sproutStatus.mode;

  // Determines which sprite should be displayed based on the status from Python.
  // If the controller is not running or the Arduino is disconnected,
  // display the default idle sprite.
  const spriteName =
    sproutStatus.running && sproutStatus.connected
      ? sproutStatus.sprite
      : "idle";

  // Retrieves the corresponding image path from SPROUT_SPRITES.
  // Falls back to the idle sprite if Python has not returned a valid sprite name.
  //
  // This does not require its own useState because it is derived from sproutStatus.
  // Whenever sproutStatus changes, React recalculates currentSprite.
  const currentSprite =
    SPROUT_SPRITES[spriteName] || SPROUT_SPRITES.idle;

  const testingMode = selectedMode === "TESTING"; // Presets and parameters works
  const playingMode = selectedMode === "PLAYING"; // Read-only view of the saved presets
  const locked = !testingMode && !playingMode; // Every other mode = grayed out

  // The selected gestures by name, e.g. "Left hand up, Right hand up". Shown as text in Playing mode.
  const selectedGestureNames = gestureOptions
    .filter(gesture => selectedGestures.includes(gesture.id))
    .map(gesture => gesture.label)
    .join(", ");

  // Preview also needs the controller and Arduino to be running.
  const canPreview = sproutStatus.running && sproutStatus.connected && testingMode;

  // Reverses the log order so the oldest entries appear first and the newest entries appear at the bottom.
  // slice() creates a copy so the original React state is not modified.
  const displayedLogs = logs.slice().reverse();

  return (
    <div className="app">
      <h1>Sprout GUI</h1>

      {/* Top row : camera, Sprout sprite, and mode buttons. */}
      <div className="top">
        <div className="camera">
          <p className="personStatus">
            <span>Person Present:</span>

            {/* Changes the indicator's CSS class based on detection status. */}
            {/* The dot is green only when the controller and camera are running and a person is present. */}
            <span
              className={`dot ${
                sproutStatus.running &&
                sproutStatus.camera_active &&
                sproutStatus.person_present
                  ? "detected"
                  : "notDetected"
              }`}
            ></span>

            {/* Uses a conditional expression to choose the displayed message. */}
            <span>
              {!sproutStatus.running || !sproutStatus.camera_active
                ? "Camera unavailable"
                : sproutStatus.person_present
                  ? "Yes"
                  : "No"}
            </span>
          </p>

          {/* Displays the camera feed if Python reports that the camera is active. */}
          <div className="cameraBox">
            {sproutStatus.camera_active ? (
              // The browser opens /video and continuously receives JPEG frames.
              // Python processes the frames before they are sent.
              <img
                src="/video"
                alt="Live camera feed showing Sprout's person detection"
                className="cameraFeed"
              />
            ) : (
              <p>Camera unavailable</p>
            )}
          </div>
        </div>

        {/* Displays a visual representation of Sprout's current behavior. */}
        <div className="sprout">
          <p>Sprout</p>

          <div className="spriteBox">
          {/* Both static PNGs and animated WebPs can be displayed
          using the img element.

          The key changes only when the sprite changes, causing
          React to recreate the image element when switching states.
          This helps restart the animation when entering Greeting mode. */}
          <img
          key={currentSprite}
          className="sproutSprite"
          src={currentSprite}
          alt={`Sprout: ${spriteName || "idle"}`}
          />
      </div>
    </div>

        {/* Mode selection buttons. */}
        <div className="modes">
          {/* When clicked, call changeMode() with the mode name. */}
          {/* activeMode is applied when the button matches the selected mode. */}
          <button
            className={selectedMode === "BREATHING" ? "activeMode" : ""}
            onClick={() => changeMode("Breathing")}
          >
            Breathing
          </button>

          <button
            className={selectedMode === "GREETING" ? "activeMode" : ""}
            onClick={() => changeMode("Greeting")}
          >
            Greeting
          </button>

          <button
            className={selectedMode === "IDLE" ? "activeMode" : ""}
            onClick={() => changeMode("Idle")}
          >
            Idle
          </button>

          <button
            className={selectedMode === "PLAYING" ? "activeMode" : ""}
            onClick={() => changeMode("Playing")}
          >
            Playing
          </button>

          <button
            className={selectedMode === "TESTING" ? "activeMode" : ""}
            onClick={() => changeMode("Testing")}
          >
            Testing
          </button>
        </div>
      </div>

      {/* Displays backend connection or controller errors. */}
      {/* && conditionally renders the element only when an error exists. */}
      {(connectionError || sproutStatus.error) && (
        <p className="errorMessage">
          {connectionError || sproutStatus.error}
        </p>
      )}

      {/* Bottom row : activity log on the left and settings on the right. */}
      <div className="bottom">

        {/* Displays activity log panel. */}
        <div className="log">
          <h3>Log</h3>

          {/* ref connects this element to logContainerRef for automatic scrolling. */}
          <div className="logEntries" ref={logContainerRef}>
            {/* Displays a placeholder if there are no messages. */}
            {/* Otherwise, map() creates a paragraph for every log entry. */}
            {displayedLogs.length === 0 ? (
              <p className="emptyLog">No activity yet.</p>
            ) : (
              displayedLogs.map((entry, index) => (
                // entry.time is the timestamp and entry.message is the activity.
                <p key={`${entry.time}-${index}`}>
                  <span className="logTime">[{entry.time}]</span>{" "}
                  {entry.message}
                </p>
              ))
            )}
          </div>
        </div>

        {/* Presets and parameters */}
        {/* Testing: editable. Playing: read-only view. Other modes: greyed out. */}
        <div className={`settings ${locked ? "locked" : ""} ${playingMode ? "playing" : ""}`}>
          <div className="parameters">
            <div className="slider">
              <label>Amplitude</label>
              <input type="range" min="1" max="10" value={amplitude} disabled={!testingMode} onChange={event => setAmplitude(Number(event.target.value))} />
              <span className="sliderValue">{amplitude}</span>
            </div>

            <div className="slider">
              <label>Duration</label>
              <input type="range" min="1" max="10" value={duration} disabled={!testingMode} onChange={event => setDuration(Number(event.target.value))} />
              <span className="sliderValue">{duration}</span>
            </div>
          </div>

          {/* Buttons are hidden in Playing mode. */}
          {!playingMode && (
            <div className="buttons">
              <button
                onClick={previewPreset}
                disabled={!canPreview}
                title={canPreview ? "" : "Switch to Testing mode to preview"}
              >
                Preview
              </button>
              <button
                onClick={stopSprout}
                disabled={!canPreview}
                title={canPreview ? "" : "Switch to Testing mode to stop"}>
                  Stop
                </button>
            </div>
          )}

          {/* Divider */}
          {!playingMode && (
            <div>
              <hr style={{ border: 'none', borderTop: '1px solid #ccc', margin: '5px 0' }} />
            </div>
          )}

          {/* Success or error message from the last Preview or Save. */}
          {!playingMode && formMessage && (
            <p className={`formMessage ${formMessage.kind}`}>
              {formMessage.text}
            </p>
          )}

          {/* The name field is only needed when saving, so it is hidden in Playing mode. */}
          {/* value + onChange connect the box to the presetName variable */}
          {!playingMode && (
            <input
              type="text"
              placeholder="Preset name"
              maxLength={40}
              value={presetName}
              disabled={!testingMode}
              onChange={event => setPresetName(event.target.value)}
            />
          )}

          {/* Choosing the first option ("") clears the form for a new preset. */}
          {/* Usable in Testing and Playing, so saved presets can be viewed in both. */}
          <select
            value={selectedPresetName}
            disabled={locked}
            onChange={event => selectPreset(event.target.value)}
          >
            <option value="">Select from saved presets</option>
            {presets.map(preset => (
              <option key={preset.name} value={preset.name}>
                {preset.name}
              </option>
            ))}
          </select>

          <div className="triggers">
            <input
              type="text"
              placeholder={playingMode ? "No vocabulary" : 'Vocabulary: "hello", "hi"'}
              value={vocabularyText}
              disabled={!testingMode}
              onChange={event => setVocabularyText(event.target.value)}
            />

            <span>OR</span>

            {/* A dropdown made from <details>, with a checkbox for each gesture. */}
            {playingMode ? (
              <input
                type="text"
                placeholder="No recognized gestures"
                value={selectedGestureNames}
                disabled
              />
            ) : (
              <details className="multiSelect">
                <summary>
                  {selectedGestures.length === 0
                    ? "Recognized gestures"
                    : gestureOptions
                      .filter(gesture => selectedGestures.includes(gesture.id))
                      .map(gesture => gesture.label)
                      .join(", ")}
                </summary>

                <div className="multiSelectOptions">
                  {gestureOptions.map(gesture => (
                    <label key={gesture.id}>
                      <input
                        type="checkbox"
                        checked={selectedGestures.includes(gesture.id)}
                        disabled={!testingMode}
                        onChange={() => toggleGesture(gesture.id)}
                      />
                      {gesture.label}
                    </label>
                  ))}
                </div>
              </details>
            )}
          </div>

          {!playingMode && (
            <div className="buttons">
              <button onClick={savePreset} disabled={!testingMode}>Save</button>
              <button
                onClick={deletePreset}
                disabled={!testingMode || !selectedPresetName}
                title={selectedPresetName ? "" : "Choose a saved preset to delete"}
              >
                Delete
              </button>
            </div>
          )}
        </div>

      </div>
    </div>
  );
}

// main.jsx imports App and renders it into the webpage.
export default App;
