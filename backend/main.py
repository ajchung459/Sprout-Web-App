import asyncio # Asyncio : lets the camera streaming endpoint wait without blocking the server
from contextlib import asynccontextmanager # Manages startup and shutdown of FastAPI
from fastapi import FastAPI, HTTPException # Creates API endpoints and handles request errors
from fastapi.responses import StreamingResponse # Sends camera frames continuously to React
from pydantic import BaseModel, Field # Describes and automatically checks the data React sends

import presets # Saves and loads presets (presets.py)
import vocabulary # Checks that words can be recognized by Vosk (vocabulary.py)
from sprout_controller import SproutController, MODEL_PATH # Imports Sprout's existing controller logic and the location of the Vosk model

controller = SproutController() # Creates one controller shared by all API endpoints - this ensures that the camera and Arduino are managed by the same controller.


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Starts Sprout when FastAPI starts and shuts it down when FastAPI stops.

    FastAPI's lifespan function manages resources that should 
    remain available for the entire time the server is running.
    """
    presets.seed_defaults() # Creates the starter preset (greet) the first time only
    controller.start() # Starts the camera/microphone/Arduino worker thread

    try:
        # yield separates startup from shutdown.
        # Code before yield runs when FastAPI starts.
        # FastAPI serves requests while execution is paused at yield.
        # Code after yield runs when FastAPI shuts down.
        yield # Allows FastAPI to serve requests while the controller runs
    finally:
        controller.stop() # Requests hardware cleanup on shutdown

# Creates the FastAPI application.
# lifespan specifies the function responsible for startup and shutdown.
app = FastAPI(lifespan=lifespan)


@app.get("/") # Defines endpoints responding to GET requests - GET requests retrieve information without requesting a change.
def home():
    """
    Basic endpoint for checking whether the backend is responding.

    Returns: dict -- A message confirming that the backend is running.
    """
    return {"message": "Sprout backend running"}


@app.get("/status")
def get_status():
    """
    Returns the latest mode, person detection, and hardware status.

    React requests this endpoint every second to update the interface.
    """
    return controller.get_status()

# Defines endpoints responding to POST requests - POST requests are used here to request changes to Sprout's behavior.
@app.post("/mode/{mode}")
def change_mode(mode: str):
    """
    Receives a mode button request from React and queues the corresponding mode change in the controller.
    """
    # Maps the button labels used by React to the uppercase state names used internally by the Python controller.
    commands = {
        "Idle": "IDLE",
        "Breathing": "BREATHING",
        "Greeting": "GREETING",
        "Playing": "PLAYING",
        "Testing": "TESTING"
    }

    if mode not in commands:
        raise HTTPException(status_code=400, detail="Invalid mode")

    try:
        # Adds the mode change to the controller's queue.
        # The controller's worker thread will process it.
        controller.change_mode(commands[mode])
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error))


    return {
        "mode": mode,
        "status": "queued" # "queued" means the mode change has been requested, not necessarily that the Arduino has completed the action.
    }


@app.get("/logs")
def get_logs():
    """
    Returns recent activity messages from the controller.
    """
    return {"logs": controller.get_logs()}

class PresetIn(BaseModel):
    """
    The shape of a preset sent by React.
    FastAPI checks every incoming request against this automatically 
    and rejects it with an error if something is missing or out of range.
    """
    name: str = Field(min_length=1, max_length=40)
    words: list[str] = [] # Any of these spoken words triggers the preset
    gestures: list[str] = [] # Any of these gestures triggers the preset
    amplitude: int = Field(ge=1, le=10) # ge = greater or equal, le = less or equal
    duration: int = Field(ge=1, le=10)

@app.get("/presets")
def get_presets():
    """
    Returns every saved preset (used to fill the Saved presets dropdown).
    """
    return {"presets": presets.list_presets()}

@app.post("/presets")
def save_preset(preset: PresetIn):
    """
    Creates a preset, or updates the one with the same name.
    """
    name = preset.name.strip()

    if not name:
        raise HTTPException(status_code=400, detail="Name cannot be blank")

    # Clean the words: lowercase, trim extra spaces, drop blanks and repeats.
    # Phrases such as "good morning" are allowed.
    words = []
    for word in preset.words:
        word = " ".join(word.lower().split())

        if len(word) > 40:
            raise HTTPException(status_code=400, detail=f'"{word}" is too long')

        if word and word not in words:
            words.append(word)

    # Only gestures that Sprout can actually recognize are accepted.
    valid_gestures = {gesture["id"] for gesture in presets.GESTURES}
    gestures = []
    for gesture in preset.gestures:
        if gesture not in valid_gestures:
            raise HTTPException(status_code=400, detail=f"Unknown gesture: {gesture}")

        if gesture not in gestures:
            gestures.append(gesture)

    if not words and not gestures:
        raise HTTPException(status_code=400, detail="Add at least one word or gesture")

    if len(words) > 20:
        raise HTTPException(status_code=400, detail="A preset can have at most 20 words")

    # "stop" must always stop Sprout, so no preset word may contain it.
    if any("stop" in word.split() for word in words):
        raise HTTPException(status_code=400, detail='Words containing "stop" are reserved, because saying "stop" always stops Sprout.')

    # Reject words the speech recognizer does not know.
    # If the model could not be used, this returns None and the check is skipped.
    unknown = vocabulary.find_unknown_words(words, MODEL_PATH)

    if unknown:
        listed = ", ".join(f'"{word}"' for word in unknown)
        raise HTTPException(status_code=400, detail=f"Sprout can't recognize: {listed}. Check the spelling or try a different word.")

    data = {
        "name": name,
        "words": words,
        "gestures": gestures,
        "amplitude": preset.amplitude,
        "duration": preset.duration
    }

    try:
        saved = presets.save_preset(data)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) # 409 = conflict

    return {"preset": saved}

@app.delete("/presets/{name}")
def delete_preset(name: str):
    """
    Deletes a preset by name.
    """
    if not presets.delete_preset(name):
        raise HTTPException(status_code=404, detail="Preset not found")

    return {"deleted": name}

@app.get("/gestures")
def get_gestures():
    """
    Returns every gesture Sprout can recognize (used to fill the Recognized gestures dropdown).
    """
    return {"gestures": presets.GESTURES}

class PreviewIn(BaseModel):
    """
    The shape of a preview request sent by React: just the two slider values.
    """
    amplitude: int = Field(ge=1, le=10)
    duration: int = Field(ge=1, le=10)

@app.post("/preview")
def preview(request: PreviewIn):
    """
    Runs the greet motion once with the given amplitude and duration, without saving anything.
    """
    try:
        controller.preview(request.amplitude, request.duration)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) # 503 = not available
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) # 409 = not possible right now

    return {"status": "queued"}

@app.post("/stop")
def stop():
    """
    Deflates Sprout and cancels any motion in progress (the Stop button).
    """
    try:
        controller.request_stop()
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) # 503 = not available

    return {"status": "queued"}

async def camera_frames():
    """
    Continuously sends the latest processed camera frame.

    The controller opens the camera only once. This function
    reads the frames already captured by the controller.

    async allows the function to wait without blocking other requests handled by FastAPI.

    Instead of returning one result, this function repeatedly yields frames.
    """
    while True:
        frame = controller.get_frame() # Retrieves the latest processed camera frame (JPEG bytes)

        if frame is not None:
            # Constructs one frame of an MJPEG stream.
            # MJPEG sends a sequence of JPEG images over one HTTP connection.
            #
            # --frame marks the beginning of an image.
            # Content-Type identifies the image format.
            # \r\n represents HTTP-style line endings.
            # + frame inserts the actual JPEG image bytes.
            #
            # b prefix indicates a bytes object rather than a regular string.
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n"
                + frame
                + b"\r\n"
            )

        await asyncio.sleep(0.1) # Waits briefly before sending the next frame
        # Waits 0.1 seconds before checking for another frame.
        # await allows FastAPI to handle other requests during the wait.


@app.get("/video")
async def video():
    """
    Streams camera frames in a format supported by an HTML img element.

     React can display this stream using: <img src="/video" />
    """
    # StreamingResponse sends data incrementally rather than waiting
    # for all of it to be available.
    #
    # multipart/x-mixed-replace tells the browser that the response
    # contains multiple parts that replace one another.
    #
    # boundary=frame matches the --frame separator used above.
    return StreamingResponse(
        camera_frames(),
        media_type="multipart/x-mixed-replace; boundary=frame"
    )
