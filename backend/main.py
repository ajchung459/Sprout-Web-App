
import asyncio # Asyncio : lets the camera streaming endpoint wait without blocking the server
from contextlib import asynccontextmanager # Manages startup and shutdown of FastAPI
from fastapi import FastAPI, HTTPException # Creates API endpoints and handles request errors
from fastapi.responses import StreamingResponse # Sends camera frames continuously to React

from sprout_controller import SproutController # Imports Sprout's existing controller logic

controller = SproutController() # Creates one controller shared by all API endpoints - this ensures that the camera and Arduino are managed by the same controller.


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Starts Sprout when FastAPI starts and shuts it down when FastAPI stops.

    FastAPI's lifespan function manages resources that should 
    remain available for the entire time the server is running.
    """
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

    RETURNS :
    dict
        A message confirming that the backend is running.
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
        "Playing": "PLAYING"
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
