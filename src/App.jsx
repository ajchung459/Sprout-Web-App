
import "./App.css";

function App() {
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
    <button>Breathing</button>
    <button>Greeting</button>
    <button>Idle</button>
    <button>Playing</button>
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
