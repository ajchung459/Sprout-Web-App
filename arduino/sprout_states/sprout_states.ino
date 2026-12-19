// Assigns meaningful names to the Arduino pins for pump and vales
#define PUMP     5
#define INVALVE  4
#define OUTVALVE 3

enum Mode { //enum defines set of named values
  MODE_IDLE, // no active pneumatic action
  MODE_BREATHING, //Repeats inhale, hold, exhale, hold cycle
  MODE_TIMED_INHALE, //Inhale for a specified duration, then hold
  MODE_TIMED_EXHALE, //Exhale for a specified duration, then idle
  MODE_GESTURE_SEQUENCE, //Performs inhale, hold, exhale sequence for a gesture
  MODE_HOLD // All hardware outputs off - holds action
};

Mode mode = MODE_IDLE; // Store current operating mode - Sprout is idle until command or gesture arrives

// Limits for the INFLATE command, in milliseconds
// 2200 ms is the longest inflation Sprout already did (the GREET command)
const long INFLATE_MIN_MS = 200;
const long INFLATE_MAX_MS = 5000;

unsigned long modeStart = 0; // Time (in ms since Arduino startup) when an action began/current mode started - used to determine when to transition to next action
unsigned long actionDuration = 0; // Duration (in ms) of the current action - how long the current action should last & used to determine when to transition to next action

// One complete cycle : 1000 + 150 + 1000 + 300 = 2450 ms or 2.45 seconds
unsigned long breatheInMs = 1000; // Time spent actively inflating/inhaling
unsigned long breatheHoldInMs = 150; // Time spent holding during inhalation
unsigned long breatheOutMs = 1000; // Time spent actively deflating/exhaling
unsigned long breatheHoldOutMs = 300; // Time spent holding during exhalation - pause before next inhale

// Tracks which breathing phase is currently active
// 0 = inhale, 1 = hold after inhale, 2 = exhale, 3 = hold after exhale.
int breathePhase = 0;
unsigned long phaseStart = 0; // Time (in ms since Arduino startup) when the current breathing phase began - used to determine when to transition to next phase

// Gesture sequence timing
 // 0 = inhale, 1 = hold, 2 = exhale
int gestureStage = 0; // Tracks which stage of the gesture sequence is currently active
unsigned long gestureStageStart = 0; // Time (in ms since Arduino startup) when the current gesture stage began - used to determine when to transition to next stage
unsigned long gestureInhaleMs = 0; // Duration of inflation/inhalation for the current gesture sequence
unsigned long gestureHoldMs = 3000; // Duration of hold for the current gesture sequence - all gestures hold for 3000 ms
unsigned long gestureExhaleMs = 1000; // Duration of deflation/exhalation for the current gesture sequence - all gestures exhale for 1000 ms
String gestureLabel = ""; // Used for debugging messages sent back to computer

/**
 * Turns off all hardware outputs (pump and valves) to stop any pneumatic action.
 * Does NOT necessarily release the air inside Sprout
 */
void allOff() {
  digitalWrite(PUMP, LOW); // Deactivate pump
  digitalWrite(INVALVE, LOW); // Close inlet valve
  digitalWrite(OUTVALVE, LOW);  // Close outlet valve
}

/**
 * Turns on the pump and opens the inlet valve to inflate Sprout.
 * Closes the outlet valve to prevent air from escaping.
 */
void inhaleOn() {
  digitalWrite(OUTVALVE, LOW); // Close outlet valve
  digitalWrite(INVALVE, HIGH); // Open inlet valve
  digitalWrite(PUMP, HIGH); // Activate pump
}

/**
 * Turns off the pump and opens the outlet valve to deflate Sprout.
 * Closes the inlet valve to prevent air from entering.
 */
void exhaleOn() {
  digitalWrite(PUMP, LOW); // Deactivate pump
  digitalWrite(INVALVE, LOW); // Close inlet valve
  digitalWrite(OUTVALVE, HIGH); // Open outlet valve
}

// Separate start and update functions because initializing an action resets its timer every time loop runs, and the action never progresses 
/**
 * Called when Arduino receives the commend "BREATHE"
 * Sets the mode to MODE_BREATHING (1) and initializes the breathing phase and timing.
 */
void startBreathing() {
  mode = MODE_BREATHING;
  breathePhase = 0; // Begin at inhale phase
  phaseStart = millis(); // Record when this phase started
  inhaleOn(); // Begin inflation
  Serial.println("MODE: BREATHING"); // Prints status message to serial monitor for debugging
}

/**
 * Called when Arduino receives the command "STOP"  
 * Stops current active action and turns off all hardware outputs (pump and valves) to stop any pneumatic action.
 */
void stopAll() {
  mode = MODE_IDLE; // Stop running active state
  allOff(); // Turn off pump and valves
  Serial.println("MODE: IDLE / ALL OFF");
}

/**
 * Called when Arduino receives the command "HOLD" or when a timed inhale action completes.
 * Stops current active action and turns off all hardware outputs (pump and valves) to stop any
 */
void holdSprout() {
  mode = MODE_HOLD;
  allOff();
  Serial.println("MODE: HOLD");
}

/**
 * Begins an inhalation that lasts a specified duration
 * Called when Arduino receives the command "GREET" or when a timed inhale action is requested.
 * Sets the mode to MODE_TIMED_INHALE (2) and initializes the action duration and timing
 * 
 * @param durationMs The duration of the inhale action in milliseconds
 * @param label A label for the action, used for debugging messages
 */
void startTimedInhale(unsigned long durationMs, const char* label) {
  mode = MODE_TIMED_INHALE; // loop() keeps track of duration
  modeStart = millis(); // Remember when inflation began
  actionDuration = durationMs; // Save the duration of the inhale action so we know when to transition to the next action
  inhaleOn(); // Start pump and inlet valve

  // Prints readable debugging message to serial monitor
  Serial.print("ACTION: ");
  Serial.print(label);
  Serial.print(" inhale for ");
  Serial.print(durationMs);
  Serial.println(" ms");
}

/**
 * Begins an exhalation that lasts a specified duration
 * Called when Arduino receives the command "EXHALE" or when a timed exhale action is requested.
 * Sets the mode to MODE_TIMED_EXHALE (3) and initializes the action duration
 * 
 * @param durationMs The duration of the exhale action in milliseconds
 * @param label A label for the action, used for debugging messages 
 */
void startTimedExhale(unsigned long durationMs, const char* label) {
  mode = MODE_TIMED_EXHALE; // loop() keeps track of duration
  modeStart = millis(); // Remember when exhalation began
  actionDuration = durationMs; // Save the duration of the exhale action so we know when to transition to the next action
  exhaleOn(); // Turns off pump and opens outlet valve

  // Prints readable debugging message to serial monitor
  Serial.print("ACTION: ");
  Serial.print(label);
  Serial.print(" exhale for ");
  Serial.print(durationMs);
  Serial.println(" ms");
}

/**
 * Initializes complete gesture sequence with inhale (0), hold (1), and exhale (2) stages.
 * Called when Arduino receives the command "PLAY_RIGHT" or "PLAY_LEFT" or when a gesture sequence is requested.
 * Sets the mode to MODE_GESTURE_SEQUENCE (4) and initializes the gesture stage, timing, and label for debugging messages.
 */
void startGestureSequence(const char* label, unsigned long inhaleMs) {
  mode = MODE_GESTURE_SEQUENCE;
  gestureStage = 0;
  gestureStageStart = millis(); // Remember when the gesture sequence began

  gestureLabel = label; // Store label for debugging messages
  gestureInhaleMs = inhaleMs; // Store inhale duration for this gesture sequence

  inhaleOn(); // Start inhaling

  Serial.print("GESTURE START: ");
  Serial.println(gestureLabel);
}

// Use millis() instead of delay() because the latter pauses all program exection
/**
 * Updates the current gesture sequence based on the elapsed time since the last stage began.
 * Transitions between inhale, hold, and exhale stages based on the specified durations for each stage.
 * Called repeatedly in the loop() function while the mode is MODE_GESTURE_SEQUENCE (4).
 * 
 * Non-blocking (can continue to receive commands while gesture sequence is running)
 */
void updateGestureSequence() {
  unsigned long now = millis(); // Get current time in milliseconds since Arduino startup
  unsigned long elapsed = now - gestureStageStart; // Calculates time elapsed since current stage began

  if (gestureStage == 0 && elapsed >= gestureInhaleMs) { // If the current stage is inhale (0) and the elapsed time exceeds the specified inhale duration, transition to hold stage (1)
    gestureStage = 1;
    gestureStageStart = now; // Restart timer for new stage
    allOff(); // Stops inflation
    Serial.print("GESTURE HOLD: ");
    Serial.println(gestureLabel);
  }
  else if (gestureStage == 1 && elapsed >= gestureHoldMs) { // If the current stage is hold (1) and the elapsed time exceeds the specified hold duration, transition to exhale stage (2)
    gestureStage = 2;
    gestureStageStart = now;
    exhaleOn(); // Starts exhalation
    Serial.print("GESTURE EXHALE: ");
    Serial.println(gestureLabel);
  }
  else if (gestureStage == 2 && elapsed >= gestureExhaleMs) { // If the current stage is exhale (2) and the elapsed time exceeds the specified exhale duration, transition to idle mode (MODE_IDLE)
    allOff();
    mode = MODE_IDLE; // End sequence - no more gesture updates
    Serial.print("GESTURE DONE: ");
    Serial.println(gestureLabel);
  }
}

/**
 * Runs Sprout's repeated four-phase breathing cycle: inhale, hold, exhale, hold.
 * Called repeatedly in the loop() function while the mode is MODE_BREATHING (1).
 * Transitions between inhale, hold, exhale, and hold phases based on the specified durations for each phase.
 * 
 * PHASE 0: inhale for 1000 ms
 * PHASE 1: hold for 150 ms
 * PHASE 2: exhale for 1000 ms
 * PHASE 3: hold for 300 ms
 * Then return to phase 0.
 */
void updateBreathing() {
  unsigned long now = millis();
  unsigned long elapsed = now - phaseStart;

  if (breathePhase == 0 && elapsed >= breatheInMs) { // If the current phase is inhale (0) and the elapsed time exceeds the specified inhale duration, transition to hold phase (1)
    breathePhase = 1;
    phaseStart = now; // Restart timer for new phase
    allOff();
  }
  else if (breathePhase == 1 && elapsed >= breatheHoldInMs) { // If the current phase is hold (1) and the elapsed time exceeds the specified hold duration, transition to exhale phase (2)
    breathePhase = 2;
    phaseStart = now; 
    exhaleOn();
  }
  else if (breathePhase == 2 && elapsed >= breatheOutMs) { // If the current phase is exhale (2) and the elapsed time exceeds the specified exhale duration, transition to hold phase (3)
    breathePhase = 3;
    phaseStart = now;
    allOff();
  }
  else if (breathePhase == 3 && elapsed >= breatheHoldOutMs) { // If the current phase is hold (3) and the elapsed time exceeds the specified hold duration, transition back to inhale phase (0)
    breathePhase = 0;
    phaseStart = now;
    inhaleOn();
  }
}

/**
 * Takes a complete text command over serial and decides which action to take based on the command.
 * Commands are case-insensitive and whitespace is trimmed.
 */
void handleCommand(String cmd) {
  cmd.trim();
  cmd.toUpperCase();

  // Handles commands received over serial and calls the appropriate function to perform the action
  if (cmd == "BREATHE") {
    startBreathing();
  }
  else if (cmd == "STOP") {
    stopAll();
  }
  else if (cmd == "HOLD") {
    holdSprout();
  }
  else if (cmd == "EXHALE") {
    startTimedExhale(1600, "manual");
  }
  else if (cmd == "GREET") {
    startTimedInhale(2200, "greeting");
  }
  else if (cmd == "PLAY_RIGHT") {
    // Short burst, hold 3 sec, then exhale
    startGestureSequence("right hand short burst", 300);
  }
  else if (cmd == "PLAY_LEFT") {
    // Moderate burst, hold 3 sec, then exhale
    startGestureSequence("left hand moderate burst", 650);
  }
  else if (cmd.startsWith("INFLATE ")) {
    // "INFLATE 1500" inflates for 1500 ms and then holds. The time is clamped to the limits above.
    long ms = cmd.substring(8).toInt(); // toInt() returns 0 if the text is not a number

    if (ms <= 0) {
      Serial.println("BAD INFLATE VALUE");
    } else {
      startTimedInhale((unsigned long) constrain(ms, INFLATE_MIN_MS, INFLATE_MAX_MS), "inflate");
    }
  }
  else { // Command unrecognized - print to serial for debugging
    Serial.print("UNKNOWN CMD: ");
    Serial.println(cmd);
  }
}

/**
 * Arduino automatically calls setup() once when the board is powered on or reset.
 * Configures the Arduino pins for pump and valves, turns off all hardware outputs, and prints a boot message to the serial monitor.
 */
void setup() {
  // Sets all pins to OUTPUT (allows Arduino to send electric signals out to external components)
  pinMode(PUMP, OUTPUT);
  pinMode(INVALVE, OUTPUT);
  pinMode(OUTVALVE, OUTPUT);

  allOff(); // Set to default state

  Serial.begin(9600);
  Serial.println("BOOT: Sprout pump/valve state machine ready");
}

/**
 * Arduino repeatedly calls loop() as long as the board is on after setup() is complete.
 * 
 * Each time loop() is called, it checks for incoming serial commands and processes them.
 * It also checks the current mode and updates the state of the pump and valves based on the elapsed time since the last action began.
 */
void loop() {
  static String buf; // Buffer for collecting incoming commands/command characters 
  // Serial data arrives one byte at a time
  // Is set as static so it retains its value between calls to loop() and can accumulate characters until a complete command is received

  while (Serial.available()) { // Check if there is any incoming serial data to read, continue reading while at least one is coming
    char c = (char) Serial.read(); // Read one character from the serial buffer

    if (c == '\n' || c == '\r') { // Each character signals the end of a command
      if (buf.length()) { // Checks if buffer is empty
        handleCommand(buf);
        buf = "";
      }
    } else {
      buf += c;
      if (buf.length() > 80) buf = ""; // Prevents buffer from growing indefinitely - discards if length exceeds 80
    }
  }

  unsigned long now = millis(); // Gets current time to check durations for active actions and transitions

  if (mode == MODE_BREATHING) {
    updateBreathing(); // Checks if the current breathing phase has completed and transitions to the next phase if necessary
  }
  else if (mode == MODE_TIMED_INHALE) {
    if (now - modeStart >= actionDuration) { // Checks if requested inflation duration has elapsed
      holdSprout();
    }
  } 
  else if (mode == MODE_TIMED_EXHALE) { // Checks if requested deflation duration has elapsed
    if (now - modeStart >= actionDuration) {
      allOff();
      mode = MODE_IDLE;
      Serial.println("ACTION DONE: exhale complete");
    }
  }
  else if (mode == MODE_GESTURE_SEQUENCE) { // Advance gesture stage if needed based on elapsed time since last stage began
    updateGestureSequence();
  }

  // MODE_IDLE and MODE_HOLD have no update branch.
  // Their outputs remain off until another command changes the mode.
}