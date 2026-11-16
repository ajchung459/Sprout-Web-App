
import cv2 # OpenCV : captures camera frames, draws texts, displays video
import json # JSON : parses Vosk speech recognition results - converts JSON strings from Vosk into Python dictionaries
import queue # Thread-safe queue for microphone audio processing and mode requests
import time # Time : tracks elapsed time for person detection, gesture detection, and command cooldowns
import serial # Serial : communicates with Arduino over USB serial port - sends and receives data
import mediapipe as mp # MediaPipe : estimates body landmarks from webcam images for gesture detection
import sounddevice as sd # Sounddevice : captures microphone audio for speech recognition
import threading # Threading : runs the camera/Arduino processing loop independently of FastAPI
from pathlib import Path # Path : locates the Vosk model relative to the project folder
from collections import deque # Deque : stores a limited number of recent log messages
from vosk import Model, KaldiRecognizer # Vosk : performs speech recognition on microphone audio using a pre-trained model
# Model loads the speech recognition model.
# KaldiRecognizer processes audio using that model.

PORT = "/dev/cu.usbmodem11301" # Must match the port of the Arduino (check Arduino IDE -> Tools -> Port)
BAUD = 9600 # Serial communication speed measured in bits per second (Must match Arduino's baud rate)

CAM_INDEX = 0 # Default camera

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "vosk-model-small-en-us-0.15"
SAMPLE_RATE = 16000

POSE_STABLE_FRAMES = 3 # Number of consecutive frames a gesture must be detected before we process it.
USER_LOST_TIMEOUT_S = 2.0 # If no person is seen for this many seconds, consider the person absent.
COMMAND_COOLDOWN_S = 0.8

HAND_RAISE_MARGIN = 5 # How far above the shoulder the wrist must be to count as "hand raised."

STATE_IDLE = "IDLE"
STATE_BREATHING = "BREATHING"
STATE_GREETING = "GREETING"
STATE_PLAYING = "PLAYING"

# SproutController groups Sprout's hardware resources, current state, and interaction logic into one object.
# 
# self refers to the particular SproutController object being used.
# Variables beginning with self. belong to that object and can be accessed by its other methods.
class SproutController:
    """
    Manages Sprout's camera, microphone, Arduino, and behavioral modes.

    FastAPI requests mode changes and reads status, while one worker
    thread handles the actual hardware and recognition logic.
    """

    def __init__(self):
        # Hardware resources are opened in the worker rather than when this file is imported.
        self.ser = None # Arduino serial connection
        self.cap = None # OpenCV camera capture object
        self.pose = None # MediaPipe pose estimator
        self.audio_stream = None # Microphone audio stream
        self.rec = None # Vosk speech recognizer

        self.mp_pose = mp.solutions.pose # Pose estimation model from MediaPipe
        self.mp_drawing = mp.solutions.drawing_utils # Draws the pose landmarks on the webcam image for visualization

        self.mode_q = queue.Queue() # Stores mode requests from the GUI
        self.audio_q = queue.Queue() # Stores microphone audio blocks

        # FastAPI and the controller's worker thread may access the same variables.
        # A lock prevents them from accessing protected data simultaneously.
        # This helps avoid race conditions where data is read while it is being updated.
        self.lock = threading.Lock() # Protects data shared by FastAPI and the worker
        self.stop_event = threading.Event() # Signals when the worker should stop
        self.thread = None # Worker thread that handles hardware and recognition logic

        self.state = STATE_IDLE # Sprout starts in IDLE and waits for a mode selection
        self.state_start = time.time()

        # Tracks whether there is an active user
        self.last_person_seen = 0.0 # Timestamp of when a person was last detected
        self.person_present = False
        self.camera_active = False
        self.connected = False # Tests whether the Arduino is connected
        self.running = False # Indicates whether the worker thread is running
        self.error = None

        # Stores the most recent camera image after converting it to JPEG bytes.
        # FastAPI retrieves these bytes to stream the camera feed to React.
        self.latest_frame = None # Most recent JPEG frame displayed by React
        self.logs = deque(maxlen=100) # Keeps the 100 most recent activity messages - deque automatically discards older messages

        self.last_command_time = 0.0 # Timestamp of last sent command
        self.last_command = None # Text of most recent command

        # Pose smoothing variables.
        self.last_pose_label = "hands_down" # Most recently detected pose - starts as hands down
        self.stable_pose_count = 0 # Counts how many consecutive frames the same pose has been detected
        self.stable_pose_label = "hands_down" # Most recently accepted stable pose - starts as hands down

        self.last_heard_text = ""
        self.last_play_pose_sent = None
        self.greeted_person = False # Prevents repeated greetings for the same visitor

    def log(self, message):
        """
        Stores a timestamped message for the GUI and prints it for debugging.
        """
        # Creates a dictionary containing the current time and message and formats time as HH:MM:SS
        entry = {
            "time": time.strftime("%H:%M:%S"),
            "message": message
        }

        # Automatically acquires the lock and releases it afterward - Prevents the GUI from reading the logs while a new entry is being added.
        with self.lock:
            self.logs.append(entry) 

        print(message) # Message printed in backend terminal

    def get_logs(self):
        """
        Returns recent activity messages, newest first.
        """
        with self.lock:
            # Copy of log returned - reversed() changes the order so the newest message appears first.
            return list(reversed(self.logs))

    def get_status(self):
        """
        Returns the latest controller status for the React interface.
        """
        # FastAPI calls this function when React requests /status.
        # The lock prevents reading protected variables during an update.
        with self.lock:
            return {
                "mode": self.state,
                "person_present": self.person_present,
                "camera_active": self.camera_active,
                "connected": self.connected,
                "running": self.running,
                "error": self.error,
                "pose": self.stable_pose_label,
                "last_heard_text": self.last_heard_text
            }

    def get_frame(self):
        """
        Returns the latest JPEG camera frame.
        """
        with self.lock:
            return self.latest_frame # FastAPI reads an already captured frame rather than opening another camera.

    def start(self):
        """
        Starts the processing loop in one background thread.
        """
        # is_alive() checks whether the existing thread is still running - prevents accidentally starting multiple controller loops.
        if self.thread is not None and self.thread.is_alive():
            return

        self.stop_event.clear() # Removes any previous shutdown request

        self.thread = threading.Thread(
            target=self.run,
            daemon=True # daemon=True means the thread does not keep Python alive by itself.
        )
        self.thread.start() # Starts executing run() independently

    def stop(self):
        """
        Requests shutdown and waits for the worker to release hardware.
        """
        self.stop_event.set() # Signals the worker to exit its main loop

        if self.thread is not None:
            self.thread.join(timeout=10) # Waits up to 10 seconds for the worker thread to finish.

    def change_mode(self, new_state):
        """
        Adds a mode request to the worker's queue.

        FastAPI does not write to Arduino directly.
        """
        if new_state not in (
            STATE_IDLE,
            STATE_BREATHING,
            STATE_GREETING,
            STATE_PLAYING
        ):
            raise ValueError("Invalid mode")

        # Prevents accepting mode requests if the controller is not running.
        if not self.get_status()["running"]:
            raise RuntimeError("Sprout controller is not running")

        # Adds the request to the queue.
        # The worker will process it during its next loop iteration.
        # This avoids having FastAPI and the worker send Arduino commands independently.
        self.mode_q.put(new_state)

    # Sends a command to the arduino
    # This prevents different parts of the program from accidentally implementing different sending behavior.
    def send(self, cmd: bytes, force=False):
        """
        Sends a command to the Arduino over serial.
        If force is False, it will not send the command if it was sent recently or if it is the same as the last command sent.

        PARAMETERS :
        cmd : bytes
            The command to send to the Arduino, as a bytes object.
            b prefix indicates bytes rather than normal Python string
            \n marks the end of a command
        force : bool, optional
            If True, the command will be sent regardless of cooldown or repetition. Default is False.
        """
        now = time.time()
        text = cmd.decode().strip() # Converts bytes to string and removes whitespace

        # Avoids sending too many commands and multiple repeated commands
        # Checks unless the command was forced
        if not force:
            if now - self.last_command_time < COMMAND_COOLDOWN_S:
                return False
            if text == self.last_command:
                return False

        if self.ser is None or not self.ser.is_open:
            raise RuntimeError("Arduino is not connected")

        self.ser.write(cmd) # Sends the command (in original bytes) to the Arduino over serial
        self.log("SEND: " + text) # Prints for debugging and records the command in the GUI log
        

        self.last_command_time = now
        self.last_command = text
        return True

    # Classifies the user's gesture/pose
    def get_pose_label(self, landmarks, img_h, img_w):
        """
        Classifies the user's gesture/pose based on the positions of the wrists and shoulders.

        PARAMETERS :
        landmarks : list of mediapipe.framework.formats.landmark_pb2.NormalizedLandmark
            The list of landmarks estimated by MediaPipe Pose.
        img_h : int
            The height of the image in pixels.
        img_w : int
            The width of the image in pixels.

        RETURNS :
        str
            The label of the detected pose
        """
        def to_xy(lm):
            """
            Converts a normalized landmark to pixel coordinates.
            """
            return int(lm.x * img_w), int(lm.y * img_h)

        # Retrieve landmarks representing the wrists and shoulders
        l_wrist = landmarks[self.mp_pose.PoseLandmark.LEFT_WRIST]
        r_wrist = landmarks[self.mp_pose.PoseLandmark.RIGHT_WRIST]
        l_shoulder = landmarks[self.mp_pose.PoseLandmark.LEFT_SHOULDER]
        r_shoulder = landmarks[self.mp_pose.PoseLandmark.RIGHT_SHOULDER]

        # Convert normalized landmarks to pixel coordinates
        # Underscore discards the x coordinate
        _, lw_y = to_xy(l_wrist)
        _, rw_y = to_xy(r_wrist)
        _, ls_y = to_xy(l_shoulder)
        _, rs_y = to_xy(r_shoulder)

        # smaller y = the point is higher on the screen
        left_up = lw_y < (ls_y - HAND_RAISE_MARGIN) # Checks if left wrist is above left shoulder by a margin
        right_up = rw_y < (rs_y - HAND_RAISE_MARGIN) # Checks if right wrist is above right shoulder by a margin

        # Determines correct gesture based on wrist and shoulder positioning
        if left_up and not right_up:
            return "left_hand_up"

        if right_up and not left_up:
            return "right_hand_up"

        return "hands_down"

    # Called automatically by sounddevice when an audio block is available
    def audio_callback(self, indata, frames, time_info, status):
        """
        Callback function for processing microphone audio.

        PARAMETERS :
        indata : numpy.ndarray
            The audio data captured from the microphone.
        frames : int
            The number of frames in the audio block.
        time_info : dict
            Timing information for the audio callback.
        status : sounddevice.CallbackFlags
            Status flags indicating if there were any issues with the audio input.
        """
        if status:
            print("AUDIO STATUS:", status)

        # Convert incoming audio data to bytes and put it in the queue for processing
        # This keeps the callback lightweight so microphone capture is not delayed.
        self.audio_q.put(bytes(indata))

    def clear_audio_queue(self):
        """
        Removes old microphone audio so commands from an earlier
        interaction cannot trigger actions later.
        """
        while True:
            try:
                self.audio_q.get_nowait() # get_nowait() removes an item without waiting for new data.
            except queue.Empty: # no more audio blocks remain.
                break

    def start_audio(self):
        """
        Starts microphone capture only when Sprout is in PLAYING
        mode and someone is present.
        """
        if self.audio_stream is not None: # Prevents opening multiple microphone streams simultaneously.
            return

        # Load the speech recognition model the first time Playing is used.
        # This avoids loading the model during startup when it may not be needed.
        if self.rec is None:
            if not MODEL_PATH.is_dir():
                raise RuntimeError(f"Vosk model not found: {MODEL_PATH}")

            model = Model(str(MODEL_PATH)) # Loads Vosk model

            # Sprout's vocabulary
            # [unk] indicates unknown words
            grammar = '["sprout", "stretch", "expand", "stop", "puff", "hello", "[unk]"]'
            self.rec = KaldiRecognizer(model, SAMPLE_RATE, grammar)

        self.clear_audio_queue()

        # Opens microphone stream
        self.audio_stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            blocksize=8000, # blocks of 8000 audio frames
            dtype="int16", # signed 16 bit integer
            channels=1, # Captures one audio channel (mono)
            callback=self.audio_callback # calls function when block is captured
        )

        try:
            self.audio_stream.start() # Start microphone capture - now start calling callback
        except Exception:
            # If microphone startup fails, release the partially opened stream.
            self.audio_stream.close()
            self.audio_stream = None
            raise # Re-raises the original error so the controller can report it

        self.log("VOICE: Listening for Playing commands")

    def stop_audio(self):
        """
        Stops microphone capture when Sprout leaves Playing
        or when the person is no longer present.
        """
        if self.audio_stream is not None:
            self.audio_stream.stop() # Stop receiving audio
            self.audio_stream.close() # Releases the microphone resource
            self.audio_stream = None
            self.log("VOICE: Listening stopped")

        self.clear_audio_queue() # Discards unprocessed audio blocks

        # Reset recognition state so partial speech is not reused later.
        if self.rec is not None:
            self.rec.Reset()

    def reset_gestures(self):
        """
        Clears gesture history when Sprout cannot respond to gestures.
        """
        self.last_pose_label = "hands_down"
        self.stable_pose_label = "hands_down"
        self.stable_pose_count = 0
        self.last_play_pose_sent = None

    def stop_motion(self):
        """
        Requests deflation and then stops active motion.

        This uses the same exhale delay as the original script.
        """
        self.send(b"EXHALE\n", force=True)
        time.sleep(1.6) # Gives Arduino time to perform the exhale
        self.send(b"STOP\n", force=True)

    # Changes Sprout's behavioral state
    def enter_state(self, new_state):
        """
        Changes Sprout's behavioral state to the specified new state.
        Resets command and gesture memory.

        Only GUI button requests change the selected mode.

        PARAMETERS :
        new_state : str
            The new state to enter.
        """
        if self.state == new_state: # If already in requested state, do nothing
            return

        # Stop listening before switching out of Playing.
        if self.state == STATE_PLAYING:
            self.stop_audio()

        # Stop the previous mode's motion before starting a different one.
        self.stop_motion()

        self.state = new_state
        self.state_start = time.time()
        self.last_command = None
        self.greeted_person = False
        self.reset_gestures()

        # Updates the shared mode value so FastAPI can report it to React.
        with self.lock:
            self.state = new_state

        # Records the new mode in the activity log.
        # "STATE: " + self.state combines the text with the current mode, producing a message such as "STATE: BREATHING".
        #
        # log() adds a timestamp, stores the message in self.logs, and prints it in the backend terminal.
        # React retrieves these messages through FastAPI's /logs endpoint.
        self.log("STATE: " + self.state)

        # Sends command to Arduino based on the selected mode.
        if self.state == STATE_IDLE:
            # Idle does not run any active behavior.
            self.send(b"STOP\n", force=True)

        elif self.state == STATE_BREATHING:
            # Breathing is allowed regardless of whether someone is present.
            self.send(b"BREATHE\n", force=True)

        elif self.state == STATE_GREETING:
            # Greeting waits for someone to be detected.
            if self.person_present:
                self.send(b"GREET\n", force=True)
                self.greeted_person = True

        elif self.state == STATE_PLAYING:
            # Playing only responds when someone is present.
            if self.person_present:
                self.send(b"HOLD\n", force=True)
                self.start_audio()

    # Respond to recognized speech commands
    def process_voice_text(self, text):
        """
        Processes recognized speech commands and triggers corresponding actions in Sprout.

        Speech does not change modes. Only the GUI buttons select modes.
        Commands are processed only when someone is present in PLAYING mode.

        PARAMETERS :
        text : str
            The recognized speech text to process.
        """
        text = text.lower().strip()
        if not text:
            return

        if self.state != STATE_PLAYING or not self.person_present:
            return

        # Records the last heard text
        self.last_heard_text = text
        self.log("HEARD: " + text)

        # Stop command has priority over other commands
        if "stop" in text:
            self.stop_motion()
            return

        # Greeting keywords no longer trigger a mode change.
        if "hello" in text or "sprout" in text:
            return

        # Expansion keywords - triggers long sequence
        if "stretch" in text or "expand" in text:
            self.send(b"PLAY_LEFT\n")
            return

        # Short inflation keyword - triggers short sequence
        if "puff" in text:
            self.send(b"PLAY_RIGHT\n")
            return

    # Process microphone audio
    # Separate capturing audio (callback) from interpreting it (this update function) -
    # microphone callback lightweight and lets recognition run in the main loop
    def update_audio(self):
        """
        Processes microphone audio from the queue and performs speech recognition using Vosk.
        If a complete speech segment is recognized, it extracts the text and processes it.
        """
        if self.state != STATE_PLAYING or not self.person_present:
            return

        # Limit work per camera frame so audio processing does not starve the camera loop.
        for _ in range(4): # range(4) allows at most four audio blocks to be processed per iteration.
            try:
                data = self.audio_q.get_nowait() # Removes oldest audio block from queue
            except queue.Empty:
                break

            # AcceptWaveform returns True when Vosk has a completed recognition result.
            if self.rec.AcceptWaveform(data):
                result = json.loads(self.rec.Result()) # Converts the JSON string returned by Vosk into a Python dictionary
                text = result.get("text", "") # Extracts the recognized text from the result dictionary
                self.process_voice_text(text) # Interpret resulting command

    # Updates person detection without automatically changing the selected mode.
    def update_person_presence(self):
        """
        Checks how recently MediaPipe detected a person.

        Person detection is active in every mode, but it only triggers
        Greeting or enables Playing when those modes are selected.
        """
        now = time.time()

        # A person is considered present if they were detected within the timeout.
        # The last_person_seen > 0 check prevents treating someone as present before the camera has detected anyone.
        detected = (
            self.last_person_seen > 0 and
            now - self.last_person_seen <= USER_LOST_TIMEOUT_S
        )

        # Do nothing if the detection status has not changed.
        # Prevents repeatedly logging the same presence information.
        if detected == self.person_present:
            return

        self.person_present = detected

        with self.lock: 
            self.person_present = detected # Updates the shared status value used by FastAPI.

        self.log("PERSON: " + ("Detected" if detected else "Not detected"))

        if self.state == STATE_GREETING:
            # Greet a newly detected visitor only once.
            if detected and not self.greeted_person:
                self.send(b"GREET\n", force=True)
                self.greeted_person = True

            # Stop greeting when the person leaves.
            elif not detected:
                self.stop_motion()
                self.greeted_person = False

        elif self.state == STATE_PLAYING:
            # Prepare Sprout to respond to gestures and voice commands.
            if detected:
                self.send(b"HOLD\n", force=True)
                self.reset_gestures()
                self.start_audio()

            else:
            # Stop listening and moving when the person leaves.
                self.stop_audio()
                self.stop_motion()
                self.reset_gestures()

        # Idle and Breathing do not change behavior based on person detection.

    # map stable hand gestures to Arduino commands if Sprout is in playing mode
    def handle_play_pose(self, pose_label):
        """
        Maps stable hand gestures to Arduino commands if Sprout is in playing mode.

        PARAMETERS :
        pose_label : str
            The label of the detected pose. Must be one of "hands_down", "left_hand_up", or "right_hand_up".
        """
        if self.state != STATE_PLAYING or not self.person_present: # Checks if Sprout is playing and someone is present
            return

        # Hands down does nothing.
        # It also resets the last sent gesture so raising a hand again can retrigger.
        if pose_label == "hands_down": # Reset gesture memory - can be re-triggered
            self.last_play_pose_sent = None
            return

        if pose_label == self.last_play_pose_sent: # Ignore same gesture if it was just sent
            return

        # Maps hand gestures to Arduino commands and updates the last sent gesture.
        if pose_label == "right_hand_up":
            if self.send(b"PLAY_RIGHT\n"):
                self.last_play_pose_sent = pose_label

        elif pose_label == "left_hand_up":
            if self.send(b"PLAY_LEFT\n"):
                self.last_play_pose_sent = pose_label

    def update_gestures(self, pose_label):
        """
        Checks for stable gestures only in PLAYING mode.

        Unlike the original loop, this function is not called in
        Idle, Breathing, or Greeting.
        """
        if self.state != STATE_PLAYING or not self.person_present:
            return

        # Compares this frame's pose to the last frame to ensure stability
        if pose_label == self.last_pose_label:
            self.stable_pose_count += 1
        else:
            self.stable_pose_count = 1
            self.last_pose_label = pose_label

        # Check whether the repeated-observation threshold has been reached.
        if self.stable_pose_count >= POSE_STABLE_FRAMES:
            # Only record a pose when it changes, rather than logging every few frames.
            if pose_label != self.stable_pose_label:
                self.stable_pose_label = pose_label

                # Updates the pose reported to the frontend.
                with self.lock:
                    self.stable_pose_label = pose_label

                self.log("POSE: " + pose_label)

                # Attempt to trigger the corresponding gesture action if in PLAYING mode.
                self.handle_play_pose(pose_label)

    def process_mode_requests(self):
        """
        Processes mode changes requested by FastAPI.

        Arduino commands and mode changes are handled by the same worker.
        """
        while True:
            try:
                requested_mode = self.mode_q.get_nowait() # Retrieves the next mode request without waiting.
            except queue.Empty:
                break # Stops processing when there are no more pending requests.

            self.enter_state(requested_mode)

    def run(self):
        """
        Main loop - processes camera frames and person detection continuously.

        Gesture and speech recognition only run in PLAYING mode
        when someone is present.
        """
        try:
            self.log("Starting Sprout interaction system...")
            self.log("Initial mode: IDLE")
            self.log("Select a mode using the web interface.")

            self.log(f"Opening serial on {PORT} at {BAUD}...") # Opens serial connection to Arduino
            self.ser = serial.Serial(PORT, BAUD, timeout=0.1) # Timeout of 0.1 seconds means read() will wait up to 0.1 seconds for data before timing out.
            time.sleep(2.0) # Waits 2 seconds for Arduino to reset after opening serial connection.

            with self.lock:
                self.connected = True

            # MediaPipe estimates body landmarks from the webcam image.
            self.pose = self.mp_pose.Pose(
                min_detection_confidence=0.6, # Value of 0.6 means 60% confident threshold
                min_tracking_confidence=0.6 # Minimum confidence for tracking landmarks across frames.
            )

            # Opens webcam
            # cv2.VideoCapture creates a video capture object.
            # CAM_INDEX selects the camera.
            # CAP_AVFOUNDATION requests macOS's camera backend.
            self.cap = cv2.VideoCapture(CAM_INDEX, cv2.CAP_AVFOUNDATION)

            if not self.cap.isOpened():
                raise RuntimeError(f"Could not open camera index {CAM_INDEX}")

            with self.lock:
                self.camera_active = True

            # Idle should not start the breathing cycle.
            self.send(b"STOP\n", force=True)

            with self.lock:
                self.running = True

            # Main loop - continues until the backend requests shutdown.
            while not self.stop_event.is_set():
                # Process GUI requests before the next camera frame.
                self.process_mode_requests()

                # ok: True if capture succeeded.
                # frame: image represented as a NumPy array.
                ok, frame = self.cap.read()

                if not ok:
                    raise RuntimeError("Frame grab failed")

                # Mirror image so the camera acts like a mirror.
                frame = cv2.flip(frame, 1)
                # Underscore discards channel count
                h, w, _ = frame.shape

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) # Converts the BGR image from OpenCV to RGB for MediaPipe processing
                results = self.pose.process(rgb) # Processes the RGB image to detect pose landmarks using MediaPipe Pose

                pose_label = "hands_down"

                if results.pose_landmarks: # Checks if MediaPipe detected any pose landmarks in the current frame. If so, it means a person is visible in the camera frame.
                    # Seeing pose landmarks means a person is currently visible.
                    self.last_person_seen = time.time()

                    # Only classify gestures if Playing is selected and a person is present.
                    if self.state == STATE_PLAYING:
                        pose_label = self.get_pose_label(results.pose_landmarks.landmark, h, w)

                    # Draw skeleton overlay
                    # POSE_CONNECTIONS defines which landmarks should be connected by lines.
                    self.mp_drawing.draw_landmarks(
                        frame,
                        results.pose_landmarks,
                        self.mp_pose.POSE_CONNECTIONS
                    )

                # Person detection runs in every mode.
                self.update_person_presence()

                # Gesture and voice processing only run in Playing with a person present.
                if self.state == STATE_PLAYING and self.person_present:
                    self.update_gestures(pose_label)
                    self.update_audio()

                # Reads arduino input
                try:
                    # readline() returns bytes.
                    # decode() converts bytes into text.
                    # errors="ignore" skips invalid characters.
                    line = self.ser.readline().decode(errors="ignore").strip()
                    if line:
                        self.log("ARDUINO: " + line)
                except serial.SerialException as error:
                    raise RuntimeError(f"Arduino read failed: {error}")

                # Text outputs for debugging
                # (10, 30) is the text's pixel position.
                # FONT_HERSHEY_SIMPLEX selects the font.
                # 0.9 is font scale.
                # (255, 255, 255) is white in OpenCV BGR format.
                # 2 is line thickness.
                cv2.putText(frame, f"state={self.state}", (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)

                # Only display gesture labels when Playing is active.
                if self.state == STATE_PLAYING and self.person_present:
                    cv2.putText(frame, f"pose={pose_label}", (10, 65),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

                    cv2.putText(frame, f"heard={self.last_heard_text}", (10, 100),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

                cv2.putText(frame, f"person_present={self.person_present}", (10, 135),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

                # Convert the processed frame to JPEG bytes for React.
                success, encoded = cv2.imencode(".jpg", frame)

                if success:
                    with self.lock:
                        self.latest_frame = encoded.tobytes()

                # No cv2.imshow() here because React displays the camera feed.

        except Exception as error:
            with self.lock:
                self.error = str(error)

            self.log("ERROR: " + str(error))

        finally:
            """
            Runs when execution leaves try block
            Leaves hardware and software in controlled state
            """
            try:
                self.stop_audio()
            except Exception as error:
                self.log("Microphone shutdown failed: " + str(error))

            # Deflates before stopping
            if self.ser is not None and self.ser.is_open:
                try:
                    self.stop_motion()
                except Exception as error:
                    self.log("Shutdown command failed: " + str(error))

            # Closes and shuts everything down
            if self.cap is not None:
                self.cap.release()

            if self.pose is not None:
                self.pose.close()

            if self.ser is not None:
                self.ser.close()

            with self.lock:
                self.connected = False
                self.camera_active = False
                self.person_present = False
                self.running = False
                self.latest_frame = None

            self.log("Sprout controller stopped.")
