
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
import presets # Saved presets: which words and gestures trigger which amplitude and duration


PORT = "/dev/cu.usbmodem1101" # Must match the port of the Arduino (check Arduino IDE -> Tools -> Port)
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
STATE_TESTING = "TESTING"

# Timing in seconds. These match the Arduino's sketch's timings, plus a small margin.
EXHALE_S = 1.6 # Time the Arduino takes to deflate
HOLD_PER_UNIT_S = 1.0 # Each unit of a preset's duration is this many seconds of holding

# Amplitude is how far Sprout inflated. The pump runs longer for a bigger amplitude.
# Amplitude 1 inflates for AMPLITUDE_MIN_MS and amplitude 10 for AMPLITUDE_MAX_MS.
# AMPLITUDE_MAX_MS is what amplitude 10 inflates for. It must not be above INFLATE_MAX_MS in the sketch.
# Tune AMPLITUDE_MIN_MS by testing: it should be the smallest inflation that gives a visible distortion.
AMPLITUDE_MIN_MS = 400
AMPLITUDE_MAX_MS = 4500 # Capable of 5000, but 4500 felt safer

def amplitude_to_ms(amplitude):
    """
    Converts an amplitude (1-10) into how many milliseconds the pump inflates Sprout.
    1 is the smallest inflation and 10 is the full inflation. The values in between are evenly spaced.
    """
    amplitude = max(1, min(10, amplitude)) # Keep it inside 1-10
    return max(AMPLITUDE_MIN_MS, round(AMPLITUDE_MIN_MS + (amplitude - 1) / 9 * (AMPLITUDE_MAX_MS - AMPLITUDE_MIN_MS)))

# Voice commands that always exist. Presets cannot use these words.
BASE_WORDS = ["stop"]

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
        self.model = None # Vosk speech model (loaded once, then reused)
        self.presets_version = -1 # Version of the presets the recognizer's vocabulary was built from
        self.scheduled = [] # Actions to run later, as (time to run, function)

        self.mp_pose = mp.solutions.pose # Pose estimation model from MediaPipe
        self.mp_drawing = mp.solutions.drawing_utils # Draws the pose landmarks on the webcam image for visualization

        self.mode_q = queue.Queue() # Stores mode requests from the GUI
        self.preview_q = queue.Queue() # Stores Preview requests from the GUI, as (amplitude, duration)
        self.stop_requested = threading.Event() # Set when the GUI's stop button is pressed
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

        # Tracks whether Sprout is currently performing a preset action.
        # This is separate from the behavioral mode because Sprout can be
        # in Playing mode without actively responding to a gesture or voice command.
        #
        # React uses this value to determine when to display the extended sprite.
        self.action_active = False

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

    def set_action_active(self, active):
        """
        Updates whether Sprout is currently performing a preset action.

        Parameters:
        active (bool) -- True when a preset action begins, False when it finishes.

        The worker thread updates this value, while FastAPI reads it
        through get_status() to determine which sprite React should display.
        """
        with self.lock:
            self.action_active = active

    def get_status(self):
        """
        Returns the latest controller status for the React interface.

        Also determines which sprite should be displayed based on
        Sprout's current behavioral mode and whether a preset is active.
        """
        # FastAPI calls this function when React requests /status.
        # The lock prevents reading protected variables during an update.
        with self.lock:

            # Sprout displays its idle sprite by default.
            sprite = "idle"

            # Only display other sprites when the controller and Arduino are available.
            if self.running and self.connected:

                # Greeting displays its own sprite whenever the mode is selected,
                # regardless of whether a person has been detected.
                if self.state == STATE_GREETING:
                    sprite = "greeting"

                # Playing displays the extended sprite only while Sprout
                # is performing a gesture- or voice-triggered preset.
                elif self.state == STATE_PLAYING and self.action_active:
                    sprite = "extend"

            # The sprite name is sent to React rather than the image itself.
            # React uses the name to select the corresponding PNG file.
            return {
                "mode": self.state,
                "person_present": self.person_present,
                "camera_active": self.camera_active,
                "connected": self.connected,
                "running": self.running,
                "error": self.error,
                "pose": self.stable_pose_label,
                "last_heard_text": self.last_heard_text,
                "action_active": self.action_active,
                "sprite": sprite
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
            STATE_PLAYING,
            STATE_TESTING
        ):
            raise ValueError("Invalid mode")

        # Prevents accepting mode requests if the controller is not running.
        if not self.get_status()["running"]:
            raise RuntimeError("Sprout controller is not running")

        # Adds the request to the queue.
        # The worker will process it during its next loop iteration.
        # This avoids having FastAPI and the worker send Arduino commands independently.
        self.mode_q.put(new_state)

    def preview(self, amplitude, duration):
        """
        Queues a preview: the greet motion with this amplitude and duration, without saving anything.
        Only allowed in TESTING mode

        Parameters:
        amplitude (int) -- Preview amplitude (1-10).
        duration (int) -- Preview hold time (1-10).

        Raises RuntimeError if the controller or Arduino is not ready,
        and ValueError if Preview is not possible right now.
        """
        status = self.get_status()

        if not status["running"] or not status["connected"]:
            raise RuntimeError("Sprout controller is not running")

        if status["mode"] != STATE_TESTING:
            raise ValueError("Switch to Testing mode to preview.")

        if self.scheduled:
            raise ValueError("Sprout is still moving. Try again in a moment.")

        # The worker runs it during its next loop iteration.
        self.preview_q.put((amplitude, duration))

    def request_stop(self):
        """
        Requests that Sprout deflate and stop, as if "stop" had been spoken.
        Like previews, the request is handled by the worker thread so that
        only one thread ever sends commands to the Arduino.

        Raises RuntimeError if the controller or Arduino is not ready.
        """
        status = self.get_status()

        if not status["running"] or not status["connected"]:
            raise RuntimeError("Sprout controller not running")

        self.stop_requested.set()

    # Sends a command to the arduino
    # This prevents different parts of the program from accidentally implementing different sending behavior.
    def send(self, cmd: bytes, force=False, allow_repeat=False):
        """
        Sends a command to the Arduino over serial.
        If force is False, it will not send the command if it was sent recently or if it is the same as the last command sent.

        PARAMETERS:
        cmd (bytes) -- The command to send to the Arduino, as a bytes object. b prefix indicates bytes rather than normal Python string. \n marks the end of a command
        force (bool, optional) -- If True, the command will be sent regardless of cooldown or repetition. Default is False.
        """
        now = time.time()
        text = cmd.decode().strip() # Converts bytes to string and removes whitespace

        # Avoids sending too many commands and multiple repeated commands
        # Checks unless the command was forced
        if not force:
            if now - self.last_command_time < COMMAND_COOLDOWN_S:
                return False
            if text == self.last_command and not allow_repeat:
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

        Parameters:
        landmarks (list of mediapipe.framework.formats.landmark_pb2.NormalizedLandmark) -- The list of landmarks estimated by MediaPipe Pose.
        img_h (int) -- The height of the image in pixels.
        img_w (int) -- The width of the image in pixels.

        Returns: str -- The label of the detected pose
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

        PARAMETERS:
        indata (numpy.ndarray) -- The audio data captured from the microphone.
        frames (int) -- The number of frames in the audio block.
        time_info (dict) -- Timing information for the audio callback.
        status (sounddevice.CallbackFlags) -- Status flags indicating if there were any issues with the audio input.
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

    def build_recognizer(self):
        """
        Creates the Vosk recognizer with the built-in voice commands plus
        every word is used by a saved preset.

        The speech model is loaded the first time (slow) and reused afterwards.
        Called when listening starts and whenever the presets change.
        """
        if self.model is None:
            if not MODEL_PATH.is_dir():
                raise RuntimeError(f"Vosk model not found: {MODEL_PATH}")

            self.model = Model(str(MODEL_PATH)) # Loads Vosk model

        # Read the version BEFORE the words, so a preset saved in between
        # makes the numbers differ and triggers another rebuild.
        version = presets.get_version()

        words = list(BASE_WORDS)

        for word in presets.all_words():
            if word not in words:
                words.append(word)

        words.append("[unk]") # [unk] indicates unknown words

        # json.dumps turns the list into the text Vosk expects: ["stop", ...]
        self.rec = KaldiRecognizer(self.model, SAMPLE_RATE, json.dumps(words))
        self.presets_version = version

        self.log(f"VOICE: Vocabulary updated ({len(words) - 1} words)")

    def start_audio(self):
        """
        Starts microphone capture only when Sprout is in PLAYING
        mode and someone is present.
        """
        if self.audio_stream is not None: # Prevents opening multiple microphone streams simultaneously.
            return

        # Builds the recognizer, loading the speech model the first time Playing is used.
        # Rebuilt every time listening starts so newly saved words are included.
        self.build_recognizer()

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
        self.scheduled = [] # A sequence waiting to finish (e.g. a greeting) is cancelled.
        self.send(b"EXHALE\n", force=True)
        time.sleep(1.6) # Gives Arduino time to perform the exhale
        self.send(b"STOP\n", force=True)

        # The previous action has ended, so the extended sprite
        # should no longer be displayed.
        self.set_action_active(False)

    # Changes Sprout's behavioral state
    def enter_state(self, new_state):
        """
        Changes Sprout's behavioral state to the specified new state.
        Resets command and gesture memory.

        Only GUI button requests change the selected mode.

        Parameters: new_state (str) -- The new state to enter.
        """
        if self.state == new_state: # If already in requested state, do nothing
            return

        # Stop listening before switching out of Playing.
        if self.state == STATE_PLAYING:
            self.stop_audio()

        # Stop the previous mode's motion before starting a different one.
        self.stop_motion()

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
        if self.state in (STATE_IDLE, STATE_TESTING):
            # Idle and Testing do not run any behavior on their own.
            # In Testing, Sprout only moves when Preview is pressed.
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
        Processes recognized speech. Speech never changes the mode.

        "stop" is a built-in command. Any other word runs the saved preset that uses it.
        This method is only called in PLAYING mode with someone present.

        Parameters: text (str) -- The recognized speech text to process.
        """
        # Lowercase and drop [unk], which Vosk reports for sounds it does not know.
        text = " ".join(word for word in text.lower().split() if word != "[unk]")

        if not text:
            return

        # Records the last heard text
        self.last_heard_text = text
        self.log("HEARD: " + text)

        # Whole words, so "stop" is not matched inside another word.
        heard_words = text.split()

        # "stop" is checked first, so it always has priority.
        if "stop" in heard_words:
            self.run_stop()
            return

        preset = presets.find_by_text(text)

        if preset is not None:
            self.run_preset(preset)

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

        # Presets were saved or deleted in the web interface: rebuild the vocabulary.
        if self.rec is None or presets.get_version() != self.presets_version:
            self.build_recognizer()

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

    def schedule(self, delay_s, action):
        """
        Runs a function after a delay, without pausing the camera loop.
        process_scheduled() checks for due actions on every pass of the main loop.
        """
        self.scheduled.append((time.time() + delay_s, action))

    def process_scheduled(self):
        """
        Runs any scheduled actions whose time has come.
        """
        if not self.scheduled:
            return

        now = time.time()
        due = [item for item in self.scheduled if item[0] <= now]

        if not due:
            return

        # Keep only the actions that are not due yet, then run the due ones in order.
        self.scheduled = [item for item in self.scheduled if item[0] > now]

        for _, action in sorted(due, key=lambda item: item[0]):
            action()

    def begin_deflate(self):
        """
        Deflates Sprout and then stops, without pausing the camera loop.
        Send EXHALE now and STOP once the exhale has finished.
        """
        self.send(b"EXHALE\n", force=True)

        # Defines the function that will run once the deflation period has ended.
        # Instead of only sending STOP, this also updates the action status
        # so React knows to return to the idle sprite.
        def finish_deflate():
            self.send(b"STOP\n", force=True)
            self.set_action_active(False)

        # Pass the function itself to schedule(), rather than calling it immediately.
        # process_scheduled() will execute finish_deflate after the delay.
        self.schedule(EXHALE_S + 0.1, finish_deflate)

    def run_stop(self, source="VOICE"):
        """
        "stop": deflate and do nothing. Works at any time, ignoring the cooldown.
        """
        self.scheduled = [] # Cancel any sequence that was waiting to finish
        self.begin_deflate()
        self.log(f"{source}: stop")

    def run_preset(self, preset):
        """
        Runs a preset: the greet motion with the preset's amplitude and duration.

        amplitude: how far Sprout inflates (the pump inflates for longer for a bigger value)
        duration: how long Sprout holds the inflated position, then it deflates

        Parameters: preset (dict) -- The preset (name, words, gestures, amplitude, duration).

        Returns: bool -- True if the preset ran, False if it was skipped (cooldown)
        """
        # Ignore new triggers while a motion is still running, so Sprout is never inflated twice in a row.
        # "stop" is not affected: it clears the schedule.
        if self.scheduled:
            return False
        
        amplitude = preset["amplitude"]
        duration = preset["duration"]
        hold_s = duration * HOLD_PER_UNIT_S

        inflate_ms = amplitude_to_ms(amplitude)
        command = f"INFLATE {inflate_ms}\n".encode()
        inflate_s = inflate_ms / 1000 + 0.2 # A small margin for the Arduino's own timing
    
        # allow_repeat lets the same preset trigger again once the cooldown has passed.
        if not self.send(command, allow_repeat=True):
            return False

        self.scheduled = [] # The new motion replaces any sequence still waiting

        # Marks the beginning of a preset action after the command has been sent.
        # Both voice and gesture recognition call run_preset(), so this handles
        # sprite changes for both types of interaction.
        #
        # get_status() will report the extended sprite if Playing mode is selected.
        self.set_action_active(True)

        self.schedule(inflate_s + hold_s, self.begin_deflate)

        self.log(f'PRESET: "{preset["name"]}" amplitude={amplitude} duration={duration} (inflate {inflate_ms} ms)')
        return True

    # map stable hand gestures to Arduino commands if Sprout is in playing mode
    def handle_play_pose(self, pose_label):
        """
        Maps stable hand gestures to Arduino commands if Sprout is in playing mode.

        Parameters: pose_label (str) -- The label of the detected pose. Must be one of "hands_down", "left_hand_up", or "right_hand_up".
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

        # A gesture only does something if a saved preset used it.
        preset = presets.find_by_gesture(pose_label)

        if preset is None:
            return

        if self.run_preset(preset):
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

    def process_preview_requests(self):
        """
        Runs Preview requests made from the web interface.
        Like mode changes, previews are handled by the worker so that only
        one thread ever sends commands to the Arduino.
        """
        while True:
            try:
                amplitude, duration = self.preview_q.get_nowait()
            except queue.Empty:
                break

            # The mode may have changed since the request was queued.
            if self.state != STATE_TESTING:
                self.log("PREVIEW: skipped (the mode changed)")
                continue

            ran = self.run_preset({"name": "preview", "amplitude": amplitude, "duration": duration})

            if not ran:
                self.log("PREVIEW: skipped (Sprout is busy)")

    def process_stop_requests(self):
        """
        Runs a Stop requested from the web interface.
        """
        if self.stop_requested.is_set():
            self.stop_requested.clear()
            self.run_stop("BUTTON")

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
                self.process_preview_requests()
                self.process_stop_requests() # After previews, so a Stop pressed right after a Preview still wins

                # Run any sequence step that is due (e.g. the deflate after a greeting).
                self.process_scheduled()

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

                # Reset the action status so React displays the idle sprite
                # when the controller shuts down or encounters an error.
                self.action_active = False

            self.log("Sprout controller stopped.")
