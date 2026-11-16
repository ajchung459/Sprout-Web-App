
import "./App.css";
import { useEffect, useRef, useState } from "react";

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
    last_heard_text: "" // Most recent recognized speech
  });

  // Stores activity messages received from Python.
  const [logs, setLogs] = useState([]);

  // Stores any error encountered while communicating with the backend.
  const [connectionError, setConnectionError] = useState("");

  // Stores a reference to the log container so we can control its scroll position - does not trigger React re-render.
  const logContainerRef = useRef(null);

  // Tracks the newest log entry to avoid scrolling on every status update - persists between renders
  const latestLogRef = useRef(null);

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
            running: false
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

  // Stores the current mode reported by the Python backend.
  // Used to highlight the corresponding mode button.
  const selectedMode = sproutStatus.mode;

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

         {/* Placeholder. */}
        <div className="sprout">
          <p>Sprout</p>
          <div className="spriteBox"></div>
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
        <div className="settings">
          <div className="buttons">
            <button disabled>Preview</button>
            <button disabled>Save</button>
          </div>

          <input
            type="text"
            placeholder="Name preset"
            disabled
          />

          {/* defaultValue="" selects the placeholder option initially. */}
          <select disabled defaultValue="">
            <option value="">Saved presets</option>
          </select>

          <div className="triggers">
            <input
              type="text"
              placeholder="Vocabulary"
              disabled
            />

            <span>OR</span>

            <select disabled defaultValue="">
              <option value="">Recognized gestures</option>
              <option>Left hand up</option>
              <option>Right hand up</option>
            </select>
          </div>

          <div className="parameters">
            <h3>Parameters</h3>

            <div className="slider">
              <label>Speed</label>
              <input type="range" min="1" max="10" disabled />
            </div>

            <div className="slider">
              <label>Duration</label>
              <input type="range" min="1" max="10" disabled />
            </div>
          </div>
        </div>

      </div>
    </div>
  );
}

// main.jsx imports App and renders it into the webpage.
export default App;
