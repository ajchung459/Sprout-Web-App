# Sprout — Interactive Robot Control Interface

Developed as part of the People and Robots Laboratory at the University of Wisconsin–Madison.

## Overview

Sprout is a pneumatic soft robot designed to explore human-robot interaction (HRI) through expressive physical deformation and multimodal communication. By changing the shape of its body, Sprout can communicate different behaviors and respond to the people around it.

This web application provides a centralized interface for controlling Sprout, monitoring its perception of its surroundings, and customizing its responses to human gestures and vocal commands.

This project expands upon the original [Sprout Motion Tracking System](https://github.com/Frovee/Sprout---Motion-Tracking), integrating its computer vision and hardware control capabilities into a full-stack web application.

## Features

- Real-time person detection and skeletal pose estimation
- Gesture recognition through spatial relationships between body landmarks
- Offline speech recognition with customizable vocabulary
- Arduino-controlled pneumatic actuation
- Live camera streaming with pose landmark visualization
- Five selectable behavioral modes
- Customizable gesture and voice-triggered presets
- Adjustable motion speed and duration parameters
- Preset creation, deletion, storage, and previewing
- Dynamic robot visualization using Blender-rendered sprites and animations
- Timestamped activity logging
- Hardware and connection status monitoring

## Behavioral Modes

| Mode | Description |
| --- | --- |
| Idle | Sprout remains inactive while person detection continues in the background. |
| Breathing | Sprout continuously performs an inhale, hold, exhale, and rest cycle. |
| Greeting | Sprout performs a greeting motion when a new person is detected. |
| Playing | Sprout responds to recognized gestures and vocal commands associated with saved presets. |
| Testing | Users can configure, preview, save, and delete custom motion presets. |

## Technologies

### Frontend

| Technology | Purpose |
| --- | --- |
| JavaScript | Implements frontend application logic and communication with the backend. |
| React | Manages the component-based interface, application state, and dynamic updates. |
| Vite | Provides the frontend development server, hot module replacement, and API request proxying. |
| HTML / JSX | Defines the structure and components of the user interface. |
| CSS | Controls the application layout, styling, and responsive behavior. |
| Blender | Used to model, render, and animate digital representations of Sprout. |
| PNG / WebP | Displays static poses and animated representations of Sprout's behavior. |

### Backend

| Technology | Purpose |
| --- | --- |
| Python | Implements computer vision, speech recognition, behavioral logic, and hardware communication. |
| FastAPI | Provides REST API endpoints connecting the React frontend to the Python controller. |
| Uvicorn | Runs the FastAPI application as an ASGI server. |
| Pydantic | Validates incoming API requests, including preset data and motion parameters. |
| OpenCV | Captures and processes webcam frames, draws visual overlays, and encodes JPEG images. |
| MediaPipe Pose | Estimates human body landmarks for person detection and gesture classification. |
| Vosk | Performs offline speech recognition using a locally stored language model and customizable vocabulary. |
| sounddevice | Captures microphone audio for speech recognition. |
| PySerial | Establishes USB serial communication between Python and Arduino. |
| threading | Allows hardware control and sensor processing to run independently of the API server. |
| queue | Provides thread-safe communication between the API, microphone callback, and controller. |
| asyncio | Supports asynchronous camera streaming without blocking other API requests. |
| JSON | Structures data exchanged between the frontend and backend and processes speech recognition results. |

### Hardware and Firmware

| Technology | Purpose |
| --- | --- |
| Arduino | Controls Sprout's pneumatic hardware through digital output signals. |
| C/C++ | Implements Arduino firmware, command parsing, and pneumatic state transitions. |
| USB Serial | Transmits behavioral commands and hardware status messages at 9600 baud. |
| Pneumatic Pump | Supplies air to inflate Sprout. |
| Inlet Valve | Controls airflow into Sprout. |
| Outlet Valve | Controls airflow out of Sprout. |

## System Architecture

The application separates user interface logic, perception and behavioral processing, and physical hardware control into three main layers.

```text
                    React / Vite
                 Web User Interface
                         |
                  HTTP / REST API
                         |
                      FastAPI
                         |
               Python SproutController
                 /       |        \
                /        |         \
         OpenCV +      Vosk +     PySerial
         MediaPipe   sounddevice      |
             |           |         Arduino
           Webcam    Microphone      |
                                Pump + Valves
```

The React frontend sends HTTP requests to FastAPI, which validates incoming data and forwards requests to the SproutController.

The controller runs in a dedicated worker thread responsible for processing camera frames, detecting gestures, interpreting speech, managing behavioral states, and communicating with Arduino.

Thread-safe queues allow the API server to request hardware actions without directly accessing the serial connection. Locks protect shared status information, camera frames, and activity logs.

Arduino implements a non-blocking finite state machine using `millis()` to manage inflation, deflation, holding, and breathing sequences while continuing to receive serial commands.

The frontend periodically retrieves controller status and activity logs. Processed camera frames are transmitted through an MJPEG stream, while Sprout's reported behavioral state determines which sprite or animation is displayed.

## Project Structure

```text
Sprout/
├── arduino/
│   └── sprout_states/
│       └── sprout_states.ino
│
├── backend/
│   ├── main.py
│   ├── sprout_controller.py
│   ├── presets.py
│   └── vocabulary.py
│
├── models/
│   └── vosk-model-small-en-us-0.15/
│
├── public/
│   └── sprites/
│       ├── sprout_idled.png
│       ├── sprout_extend.png
│       └── sprout_greet.webp
│
├── src/
│   ├── App.jsx
│   ├── App.css
│   └── main.jsx
│
├── .gitignore
├── package.json
├── vite.config.js
└── README.md
```

### Main Files

- `sprout_states.ino` — Arduino firmware responsible for controlling the pump and valves and executing serial commands.
- `sprout_controller.py` — Main interaction controller responsible for perception, speech recognition, behavioral states, motion scheduling, and hardware communication.
- `main.py` — FastAPI server and API endpoint definitions.
- `presets.py` — Creation, retrieval, storage, and management of custom presets.
- `vocabulary.py` — Validation of vocabulary against the Vosk speech recognition model.
- `App.jsx` — React interface, API requests, mode selection, preset controls, and dynamic visualization.
- `App.css` — Interface styling and responsive layout.
- `vite.config.js` — Frontend configuration and proxy routing to FastAPI.
- `public/sprites/` — Static and animated visual representations of Sprout.

## Installation and Setup

### 1. Prerequisites

Install the following before running the application:

- Git
- Node.js and npm
- Python 3.11 or another compatible Python version
- Arduino IDE
- A webcam and microphone
- An Arduino connected to Sprout's pneumatic hardware

The current hardware and camera configuration is intended primarily for macOS.

### 2. Clone the Repository

Open a terminal and run:

```bash
git clone <REPOSITORY_URL>
cd <REPOSITORY_FOLDER>
```

Replace the placeholders with the URL and folder name of this repository.

All subsequent commands should be run from the project root unless otherwise specified.

### 3. Install Frontend Dependencies

```bash
npm install
```

This installs React, Vite, and the other frontend dependencies specified in `package.json`.

### 4. Set Up the Python Environment

Create a virtual environment to isolate the backend's dependencies from other Python projects.

```bash
python3.11 -m venv .venv
```

Activate the environment on macOS or Linux:

```bash
source .venv/bin/activate
```

On Windows:

```powershell
.venv\Scripts\Activate.ps1
```

Upgrade pip:

```bash
python -m pip install --upgrade pip
```

Install the backend dependencies:

```bash
python -m pip install fastapi uvicorn pydantic pyserial opencv-python mediapipe==0.10.21 sounddevice vosk
```

The MediaPipe version is pinned because the current controller uses the legacy `mp.solutions.pose` interface.

If a `requirements.txt` file is provided, the dependencies can instead be installed using:

```bash
python -m pip install -r requirements.txt
```

### 5. Download the Vosk Speech Recognition Model

Vosk requires a separate language model that is not included when installing the Python package.

Download the following model from the [Vosk Models page](https://alphacephei.com/vosk/models):

```text
vosk-model-small-en-us-0.15
```

Alternatively, download and extract it using the terminal:

```bash
mkdir -p models

curl -L https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip \
  -o models/vosk-model-small-en-us-0.15.zip

unzip models/vosk-model-small-en-us-0.15.zip -d models
```

The extracted model must be located at:

```text
models/vosk-model-small-en-us-0.15/
```

The controller locates the model relative to the project directory, so no absolute model path is required.

### 6. Configure Arduino

Connect Arduino to the computer using a USB cable.

Open the following sketch in Arduino IDE:

```text
arduino/sprout_states/sprout_states.ino
```

In Arduino IDE:

1. Select the appropriate Arduino board under **Tools > Board**.
2. Select the connected Arduino under **Tools > Port**.
3. Upload the sketch to Arduino.
4. Close the Serial Monitor before starting the Python backend.

The firmware uses the following pin assignments:

| Component | Arduino Pin |
| --- | --- |
| Pump control | 5 |
| Inlet valve control | 4 |
| Outlet valve control | 3 |

The pins control the appropriate external hardware driver circuitry rather than directly powering the pneumatic components.

Verify that the hardware connections match the firmware before operating Sprout.

### 7. Configure the Serial Port

The serial port may differ between computers or USB connections.

On macOS, available serial devices can be listed using:

```bash
ls /dev/cu.*
```

Locate the Arduino's port, which will typically resemble:

```text
/dev/cu.usbmodem1101
```

Open `backend/sprout_controller.py` and update the following constants:

```python
PORT = "/dev/cu.usbmodem1101"
BAUD = 9600
```

Replace `PORT` with the port corresponding to the connected Arduino.

The baud rate must match the Arduino firmware:

```cpp
Serial.begin(9600);
```

On Windows, the serial port may instead resemble:

```python
PORT = "COM3"
```

### 8. Configure the Camera and Microphone

The default camera index is defined in `sprout_controller.py`:

```python
CAM_INDEX = 0
```

If the wrong camera is selected, try another index:

```python
CAM_INDEX = 1
```

The current implementation uses macOS's AVFoundation camera backend:

```python
self.cap = cv2.VideoCapture(
    CAM_INDEX,
    cv2.CAP_AVFOUNDATION
)
```

For other operating systems, this may need to be changed to:

```python
self.cap = cv2.VideoCapture(CAM_INDEX)
```

Ensure that the terminal or IDE has permission to access the camera and microphone.

On macOS, these permissions can be managed under:

```text
System Settings > Privacy & Security
```

## Running the Application

The frontend and backend must run simultaneously in two separate terminals.

### Terminal 1 — Python Backend

From the project root:

```bash
source .venv/bin/activate
cd backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The backend will initialize the Arduino connection, camera, pose estimation model, and controller worker thread.

The backend is available at:

```text
http://127.0.0.1:8000
```

Interactive API documentation is available at:

```text
http://127.0.0.1:8000/docs
```

### Terminal 2 — React Frontend

Open a second terminal and navigate to the project root.

```bash
npm run dev
```

Open the URL displayed in the terminal, typically:

```text
http://localhost:5173
```

Vite forwards API requests from the frontend to the FastAPI server running on port 8000.

Keep both terminals running while using the application.

## Using the Application

### Selecting a Mode

Use the mode buttons to switch between Idle, Breathing, Greeting, Playing, and Testing.

The selected mode is highlighted in the interface. Mode changes are queued and processed by the Python controller, which manages the transition between pneumatic behaviors.

### Person and Gesture Detection

The camera panel displays the processed webcam feed with MediaPipe pose landmarks.

The Person Present indicator reports whether a person has recently been detected.

Currently supported gesture classifications include:

- Left hand raised
- Right hand raised
- Hands down (neutral/reset state)

Gestures are classified by comparing wrist and shoulder coordinates. A gesture must remain consistent across multiple consecutive frames before it is accepted.

### Creating a Preset

1. Select Testing mode.
2. Enter a name for the preset.
3. Enter one or more vocabulary words or select recognized gestures.
4. Adjust the Speed and Duration sliders.
5. Select Preview to test the motion.
6. Select Save to store the preset.

Vocabulary can be entered as comma-separated words or phrases:

```text
"hello", "hi", "good morning"
```

A preset may contain both gesture and voice triggers.

### Playing Mode

Select Playing mode to enable interactive responses.

When a person is present, Sprout listens for vocabulary associated with saved presets and monitors recognized gestures.

Performing a configured gesture or speaking a configured word triggers the corresponding preset.

The speech recognizer's vocabulary is updated when presets change.

The word `stop` is reserved as a built-in command that cancels the current motion and requests deflation.

### Preview and Stop

Preview executes a motion using the current slider values without saving a preset.

Stop cancels scheduled motion steps and requests deflation.

These interface controls are available in Testing mode. The spoken stop command is available during Playing mode when speech recognition is active.

### Sprout Visualization

The Sprout panel displays Blender-rendered images and animations based on the controller's reported state.

- `sprout_idled.png` — Default inactive representation.
- `sprout_greet.webp` — Animated representation displayed in Greeting mode.
- `sprout_extend.png` — Extended representation displayed during an active Playing preset.

The visualization represents the controller's reported behavior rather than a direct measurement of Sprout's physical deformation.

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/` | Checks whether the backend is running. |
| GET | `/status` | Retrieves the current mode, detection status, hardware status, and visualization state. |
| GET | `/logs` | Retrieves recent activity messages. |
| GET | `/video` | Streams processed camera frames using MJPEG. |
| POST | `/mode/{mode}` | Requests a behavioral mode change. |
| GET | `/presets` | Retrieves saved presets. |
| POST | `/presets` | Creates or updates a preset. |
| DELETE | `/presets/{name}` | Deletes a saved preset. |
| GET | `/gestures` | Retrieves supported gesture options. |
| POST | `/preview` | Requests a motion preview. |
| POST | `/stop` | Requests motion cancellation and deflation. |

Example status request:

```bash
curl http://127.0.0.1:8000/status
```

Example mode change:

```bash
curl -X POST http://127.0.0.1:8000/mode/Testing
```

## Arduino Serial Commands

Python communicates with Arduino through newline-terminated text commands.

| Command | Description |
| --- | --- |
| `STOP` | Stops active motion and turns off hardware outputs. |
| `HOLD` | Stops airflow to maintain the current pneumatic position. |
| `BREATHE` | Starts the continuous breathing cycle. |
| `GREET` | Performs a timed inflation followed by a hold. |
| `EXHALE` | Performs a timed deflation. |
| `PLAY_LEFT` | Executes the original left-hand gesture sequence. |
| `PLAY_RIGHT` | Executes the original right-hand gesture sequence. |

The planned parameterized motion command is:

```text
ACT <speed> <duration>
```

This command is intended to support configurable inflation speed and hold duration.

## Current Limitations

Parameterized inflation speed is still under development.

The controller currently contains the following feature flag:

```python
ACT_SUPPORTED = False
```

While this flag is disabled, presets use the existing `GREET` command for inflation. Python schedules deflation according to the selected hold duration.

The Speed slider value is saved with each preset but does not currently change the physical pump speed.

The `ACT` command should only be enabled once the corresponding Arduino firmware, hardware compatibility, motion timing, and safe operating limits have been implemented and verified.

The digital visualization currently reflects software-reported behavioral states rather than sensor measurements of pressure or deformation.

## Troubleshooting

### Arduino connection failed

- Verify that Arduino is connected.
- Confirm that `PORT` matches the connected device.
- Close Arduino IDE's Serial Monitor.
- Check that the correct firmware has been uploaded.

### Camera unavailable or "Frame grab failed"

- Check camera permissions.
- Close other applications that may be using the webcam.
- Verify `CAM_INDEX`.
- Check that the OpenCV camera backend is appropriate for the operating system.
- Restart the Python backend.

### HTTP 503 when selecting a mode

The controller may not have initialized successfully or may have stopped after encountering a hardware or camera error.

Check the Python terminal and application activity log for the underlying error.

### Vosk model not found

Verify that the extracted model is located at:

```text
models/vosk-model-small-en-us-0.15/
```

### MediaPipe has no attribute "solutions"

The installed MediaPipe version may not support the legacy Pose API used by the controller.

With the virtual environment activated, run:

```bash
python -m pip install mediapipe==0.10.21
```

### Sprout images or animations are not displayed

Verify that the files are located in:

```text
public/sprites/
```

Check that their filenames and extensions exactly match the paths defined in `App.jsx`.

The greeting animation can be tested independently by opening:

```text
http://localhost:5173/sprites/sprout_greet.webp
```

### Frontend cannot connect to the backend

Verify that both servers are running and that the API proxy in `vite.config.js` points to:

```text
http://127.0.0.1:8000
```

## Shutting Down

Stop the frontend and backend by pressing `Ctrl+C` in their respective terminals.

During normal backend shutdown, the controller requests deflation and releases the camera, microphone, pose estimation model, and serial connection.

Deactivate the Python virtual environment:

```bash
deactivate
```

Ensure that Sprout is in a safe physical state before disconnecting its hardware. Turning off the pump does not necessarily release retained air pressure.

## Future Development

- Parameterized pneumatic actuation through the `ACT` command
- Hardware-supported inflation speed and strength control
- Additional gesture classifications
- Expanded expressive behaviors and motion sequences
- Additional animated representations of Sprout
- Closer synchronization between physical motion and digital visualization
- Improved person detection robustness
- Expanded audio-based expression and interaction
- User evaluation of gesture recognition and interface usability

## Related Resources

- [Original Sprout Motion Tracking Repository](https://github.com/Frovee/Sprout---Motion-Tracking)
- [React Documentation](https://react.dev/)
- [Vite Documentation](https://vite.dev/)
- [FastAPI Documentation](https://fastapi.tiangolo.com/)
- [OpenCV Documentation](https://docs.opencv.org/)
- [MediaPipe Documentation](https://ai.google.dev/edge/mediapipe)
- [Vosk Speech Recognition](https://alphacephei.com/vosk/)
- [PySerial Documentation](https://pyserial.readthedocs.io/)
- [Arduino Documentation](https://docs.arduino.cc/)
- [Blender Documentation](https://docs.blender.org/)

## Acknowledgments

Developed as part of research on human-robot interaction and expressive soft robotics in the People and Robots Laboratory at the University of Wisconsin–Madison, led by Professor Bilge Mutlu.
