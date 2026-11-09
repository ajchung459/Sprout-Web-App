
import "./App.css";

function App() {

  // This function is called when a mode button is clicked.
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

    // Once the backend responds, convert its JSON response into a JavaScript object.
    .then(response => response.json())

    // Print the response in the BROWSER console.
    // Example: {mode: "Breathing", command: "BREATHE"}
    .then(data => console.log(data))

    .catch(error => console.log(error));
  }

  return (
    <div className="app">
      <h1>Sprout GUI</h1>

      <div className="top">
        <div className="camera">
          <p>Person Present: <span className="dot"></span></p>
          <div className="cameraBox">Camera</div>
        </div>

        <div className="sprout">
          <p>Sprout</p>
          <div className="spriteBox"></div>
        </div>

        <div className="modes">
          {/* When clicked, call changeMode() with the mode name. */}
          <button onClick={() => changeMode("Breathing")}>
            Breathing
          </button>

          <button onClick={() => changeMode("Greeting")}>
            Greeting
          </button>

          <button onClick={() => changeMode("Idle")}>
            Idle
          </button>

          <button onClick={() => changeMode("Playing")}>
            Playing
          </button>
        </div>
      </div>

      <div className="bottom">
        <div className="log">
          <h3>Log</h3>
        </div>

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

export default App;
