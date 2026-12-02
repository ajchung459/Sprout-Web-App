import cv2 # OpenCV : captures camera frames, draws texts, displays video
import json # JSON : parses Vosk speech recognition results - converts JSON strings from Vosk into Python dictionaries
import queue # Thread-safe queue for microphone audio processing
import time # Time : tracks elapsed time for state transitions, gesture detection, and command cooldowns
import serial # Serial : communicates with Arduino over USB serial port - sends and receives data
import mediapipe as mp # MediaPipe : estimates body landmarks from webcam images for gesture detection
import sounddevice as sd # Sounddevice : captures microphone audio for speech recognition
from vosk import Model, KaldiRecognizer # Vosk : performs speech recognition on microphone audio using a pre-trained model
# Model loads the speech recognition model.
# KaldiRecognizer processes audio using that model.

PORT = "/dev/cu.usbmodem11301" # Must match the port of the Arduino (check Arduino IDE -> Tools -> Port)
BAUD = 9600 # Serial communication speed measured in bits per second (Must match Arduino's baud rate)

CAM_INDEX = 0 # Default camera

MODEL_PATH = "models/vosk-model-small-en-us-0.15"
SAMPLE_RATE = 16000

POSE_STABLE_FRAMES = 3 # Number of consecutive frames a gesture must be detected before we process it.
GREETING_TO_PLAYING_S = 18.0 # Time Sprout stays in greeting mode before transitioning to playing mode.
USER_LOST_TIMEOUT_S = 30.0 # If no person is seen for this many seconds, Sprout returns to breathing.
COMMAND_COOLDOWN_S = 0.8

HAND_RAISE_MARGIN = 5 # How far above the shoulder the wrist must be to count as "hand raised."

print(f"Opening serial on {PORT} at {BAUD}...") # Opens serial connection to Arduino
ser = serial.Serial(PORT, BAUD, timeout=0.1) # Timeout of 0.1 seconds means read() will wait up to 0.1 seconds for data before timing out.
time.sleep(2.0) # Waits 2 seconds for Arduino to reset after opening serial connection. This is important because the Arduino resets when the serial connection is opened, and we want to ensure it's ready before sending commands.

last_command_time = 0.0 # Timestamp of last sent command
last_command = None # Text of most recent command

# Sends a command to the arduino
# This prevents different parts of the program from accidentally implementing different sending behavior.
def send(cmd: bytes, force=False):
    """
    Sends a command to the Arduino over serial.
    If force is False, it will not send the command if it was sent recently or if it is the same as the last command sent.

    PARAMETERS : 
    cmd : bytes
        The command to send to the Arduino, as a bytes object.
        b prefix indicates bytes rather than normal Python string 
        \\n marks the end of a command
    force : bool, optional
        If True, the command will be sent regardless of cooldown or repetition. Default is False.
    """ 
    global last_command_time, last_command # global tells Python these assignments should update the variables defined at module level.

    now = time.time()
    text = cmd.decode().strip() # Converts bytes to string and removes whitespace

    # Avoids sending too many commands and multiple repeated commands
    # Checks unless the command was forced
    if not force:
        if now - last_command_time < COMMAND_COOLDOWN_S:
            return
        if text == last_command:
            return

    print("SEND:", text) # Prints for debugging
    ser.write(cmd) # Sends the command (in original bytes) to the Arduino over serial

    last_command_time = now
    last_command = text

mp_pose = mp.solutions.pose # Pose estimation model from MediaPipe
mp_drawing = mp.solutions.drawing_utils # Draws the pose landmarks on the webcam image for visualization

# MediaPipe estimates body landmarks from the webcam image.
pose = mp_pose.Pose(
    min_detection_confidence=0.6, # Value of 0.6 means 60% confident threshold
    min_tracking_confidence=0.6 # Minimum confidence for tracking landmarks across frames. If confidence falls below this, the landmarks may be re-detected in the next frame.
)

# Opens webcam
# cv2.VideoCapture creates a video capture object.
# CAM_INDEX selects the camera.
# CAP_AVFOUNDATION requests macOS's camera backend.
cap = cv2.VideoCapture(CAM_INDEX, cv2.CAP_AVFOUNDATION)
if not cap.isOpened():
    raise SystemExit(f"Could not open camera index {CAM_INDEX}")

# Classifies the user's gesture/pose
def get_pose_label(landmarks, img_h, img_w):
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

    # Retrieve landmarks represeting the wrists and shoulders
    l_wrist = landmarks[mp_pose.PoseLandmark.LEFT_WRIST]
    r_wrist = landmarks[mp_pose.PoseLandmark.RIGHT_WRIST]
    l_shoulder = landmarks[mp_pose.PoseLandmark.LEFT_SHOULDER]
    r_shoulder = landmarks[mp_pose.PoseLandmark.RIGHT_SHOULDER]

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

audio_q = queue.Queue()

# Called automatically by sounddevice when audio block is available
def audio_callback(indata, frames, time_info, status):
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
    audio_q.put(bytes(indata))

model = Model(MODEL_PATH) # Loads Vosk model

# Sprout's vocabulary
# [unk] indicates unknown words
grammar = '["sprout", "stretch", "expand", "stop", "puff", "hello", "[unk]"]'
rec = KaldiRecognizer(model, SAMPLE_RATE, grammar)

# Opens microphone stream
audio_stream = sd.RawInputStream(
    samplerate=SAMPLE_RATE,
    blocksize=8000, # blocks of 8000 audio frames
    dtype="int16", # signed 16 bit integer
    channels=1,
    callback=audio_callback # calls function when block is captured
)

STATE_BREATHING = "BREATHING"
STATE_GREETING = "GREETING"
STATE_PLAYING = "PLAYING"
 
state = STATE_BREATHING # Sprout starts off as breathing
state_start = time.time() # Records time when initial state is established

# Tracks whether there is an active user
last_person_seen = 0.0
person_present = False

# Pose smoothing variables.
last_pose_label = "hands_down" # Most recently detected pose - starts as hands down
stable_pose_count = 0 # Counts how many consecutive frames the same pose has been detected
stable_pose_label = "hands_down" # Most recently accepted stable post - starts as hands down

last_heard_text = ""
last_play_pose_sent = None

# Changes Sprout's behavioral state
def enter_state(new_state):
    """
    Changes Sprout's behavioral state to the specified new state.
    Resets the state timer and command memory.
    Sends command to Arduino to initiate the new state.
    
    PARAMETERS :
    new_state : str
        The new state to enter. Must be one of STATE_BREATHING, STATE_GREETING, or STATE_PLAYING.
    """
    global state, state_start, last_command, last_play_pose_sent # Reassigns these module-level variables, so Python needs global declarations.

    if state == new_state: # If already in requested state, do nothing
        return

    state = new_state
    state_start = time.time()
    # Reset command memory
    last_command = None
    last_play_pose_sent = None

    print("STATE:", state)

    # Sends command to Arduino based on the new state
    if state == STATE_BREATHING:
        send(b"BREATHE\n", force=True)

    elif state == STATE_GREETING:
        send(b"GREET\n", force=True)

    elif state == STATE_PLAYING:
        send(b"HOLD\n", force=True)

# Respond to recognized speech commands
def process_voice_text(text):
    """
    Processes recognized speech commands and triggers corresponding actions in Sprout.

    Order matters - stop is checked first and has priority over other text commands.

    PARAMETERS : 
    text : str
        The recognized speech text to process.
    """
    global last_heard_text

    text = text.lower().strip()
    if not text:
        return

    # Records the last heard text 
    last_heard_text = text
    print("HEARD:", text)

    # Stop command has priority over other commands
    # Sends commands to Arduino based on recognized text
    if "stop" in text:
        send(b"EXHALE\n", force=True)
        time.sleep(1.6) # Gives Arduino time to perform the exhale
        send(b"STOP\n", force=True)
        return

    # Greeting keywords 
    if "hello" in text or "sprout" in text:
        enter_state(STATE_GREETING)
        return

    # Expansion keywords - triggers long sequence
    if "stretch" in text or "expand" in text:
        if state == STATE_PLAYING:
            send(b"PLAY_LEFT\n")
        else:
            enter_state(STATE_GREETING)
        return

    # Short inflation keyword - triggers short sequence
    if "puff" in text:
        if state == STATE_PLAYING:
            send(b"PLAY_RIGHT\n")
        else:
            enter_state(STATE_GREETING)
        return

# Process microphone audio
# Separate capturing audio (callback) from interpreting it (this update function) - 
# microphone callback lightweight and lets recognition run in the main loop
def update_audio():
    """
    Processes microphone audio from the queue and performs speech recognition using Vosk.
    If a complete speech segment is recognized, it extracts the text and processes it.
    """
    while not audio_q.empty():
        data = audio_q.get() # Removes oldest audio block from queue

        # AcceptWaveform returns True when Vosk has a completed recognition result.
        if rec.AcceptWaveform(data): 
            result = json.loads(rec.Result()) # Converts the JSON string returned by Vosk into a Python dictionary
            text = result.get("text", "") # Extracts the recognized text from the result dictionary
            process_voice_text(text) # Interpret resulting command 

# Changes Sprout's state depending on the action the user is taking
def update_state_machine():
    """
    Decides whether to transition between Sprout's behavioral states based on user presence and elapsed time.
    
    Presence is based on how recently MediaPipe detected a person
    """
    global person_present

    now = time.time() # Get current time in seconds
    person_present = (now - last_person_seen <= USER_LOST_TIMEOUT_S) # Consider someone present if the time since their last detection is at most 30 seconds.

    if state == STATE_BREATHING: # If Sprout is breathing and a person is detected, transition to greeting mode.
        if person_present:
            enter_state(STATE_GREETING)

    elif state == STATE_GREETING: # If Sprout is greeting and no person is detected, transition back to breathing mode. If a person is present and the greeting duration has elapsed, transition to playing mode.
        if not person_present: # If no person is detected, transition back to breathing mode.
            enter_state(STATE_BREATHING)
            return

        if now - state_start >= GREETING_TO_PLAYING_S: # If greeting duration has elapsed, transition to playing mode.
            print("TRANSITION: greeting -> exhale -> playing")
            send(b"EXHALE\n", force=True)
            time.sleep(1.6) # Gives Arduino time to perform the exhale before transitioning to playing mode.
            enter_state(STATE_PLAYING)

    elif state == STATE_PLAYING: # If Sprout is playing and no person is detected, transition back to breathing mode.
        if not person_present:
            enter_state(STATE_BREATHING)

# map stable hand gestures to Arduino commands if Sprout is in playing mode
def handle_play_pose(pose_label):
    """
    Maps stable hand gestures to Arduino commands if Sprout is in playing mode.

    PARAMETERS :
    pose_label : str
        The label of the detected pose. Must be one of "hands_down", "left_hand_up", or "right_hand_up".
    """
    global last_play_pose_sent

    if state != STATE_PLAYING: # Checks if Sprout is playing
        return

    # Hands down does nothing.
    # It also resets the last sent gesture so raising a hand again can retrigger.
    if pose_label == "hands_down": # Reset gesture memory - can be re-triggered
        last_play_pose_sent = None
        return

    if pose_label == last_play_pose_sent: # Ignore same gesture if it was just sent
        return

    # Maps hand gestures to Arduino commands and updates the last sent gesture.
    if pose_label == "right_hand_up":
        send(b"PLAY_RIGHT\n")
        last_play_pose_sent = pose_label

    elif pose_label == "left_hand_up":
        send(b"PLAY_LEFT\n")
        last_play_pose_sent = pose_label

print("Starting Sprout interaction system...")
print("Modes: BREATHING -> GREETING -> PLAYING")
print("Playing mode:")
print("  right hand up = short burst, hold 3 sec, exhale")
print("  left hand up  = moderate burst, hold 3 sec, exhale")
print("Voice: hello / sprout / stop / stretch / expand / puff")
print("ESC to quit")

send(b"BREATHE\n", force=True) # Starts Arduino's breathing cycle
audio_stream.start() # Start microphone capture - now start calling callback

#Main loop - processes camera frames, detects gestures, and handles state transitions
try:
    while True: # Continues processing camera frames until the user presses ESC or the camera fails
        # ok: True if capture succeeded.
        # frame: image represented as a NumPy array.
        ok, frame = cap.read()
        if not ok:
            print("Frame grab failed")
            break
     
        # Mirror image so the camera acts like a mirror.
        frame = cv2.flip(frame, 1)
        # Underscore discards channel count
        h, w, _ = frame.shape

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) # Converts the BGR image from OpenCV to RGB for MediaPipe processing
        results = pose.process(rgb) # Processes the RGB image to detect pose landmarks using MediaPipe Pose

        pose_label = "hands_down"

        if results.pose_landmarks: # Checks if MediaPipe detected any pose landmarks in the current frame. If so, it means a person is visible in the camera frame.
            # Seeing pose landmarks means a person is currently visible.
            last_person_seen = time.time()
            pose_label = get_pose_label(results.pose_landmarks.landmark, h, w)

            # Draw skeleton overlay

            # POSE_CONNECTIONS defines which landmarks should be connected by lines.
            mp_drawing.draw_landmarks(
                frame,
                results.pose_landmarks,
                mp_pose.POSE_CONNECTIONS
            )

        # Compares this frame's pose to the last frame to ensure stability
        if pose_label == last_pose_label:
            stable_pose_count += 1
        else:
            stable_pose_count = 0
            last_pose_label = pose_label

        # Check whether the repeated-observation threshold has been reached.
        if stable_pose_count == POSE_STABLE_FRAMES:
            stable_pose_label = pose_label
            print("POSE:", stable_pose_label)

            # Attempt to trigger the corresponding gesture action if in PLAYING mode.
            handle_play_pose(stable_pose_label)

            stable_pose_count = 0

        update_audio() # Process any completed microphone audio chunks.
        update_state_machine() # Update behavioral state based on presence and time.

        # Reads arduino input
        try:
            # readline() returns bytes.
            # decode() converts bytes into text.
            # errors="ignore" skips invalid characters.
            line = ser.readline().decode(errors="ignore").strip()
            if line:
                print("ARDUINO:", line)
        except Exception:
            pass

        # Text outputs for debugging
        # (10, 30) is the text's pixel position.
        # FONT_HERSHEY_SIMPLEX selects the font.
        # 0.9 is font scale.
        # (255, 255, 255) is white in OpenCV BGR format.
        # 2 is line thickness.
        cv2.putText(frame, f"state={state}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)

        cv2.putText(frame, f"pose={pose_label}", (10, 65),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

        cv2.putText(frame, f"heard={last_heard_text}", (10, 100),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

        cv2.putText(frame, f"person_present={person_present}", (10, 135),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

        cv2.imshow("Sprout Interaction System", frame)

        if cv2.waitKey(1) & 0xFF == 27:
            break

finally:
    """
    Runs when execution leaves try block
    Leaves hardware and software in controlled state
    """
    # deflates before stopping
    send(b"EXHALE\n", force=True)
    time.sleep(1.6)
    send(b"STOP\n", force=True)

    # Closes and shuts everything down
    audio_stream.stop()
    audio_stream.close()
    cap.release()
    ser.close()
    cv2.destroyAllWindows()
