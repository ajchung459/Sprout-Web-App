
from fastapi import FastAPI

app = FastAPI() # Create an instance of the FastAPI application - Uvicorn uses this object to recieve and handle HTTP requests

# Dictionary (data structure that stores key-value pairs) that maps modes to commands
# This dictionary will be used to determine the command to send to the Arduino based on the selected mode.
#Defined outside functions for reusability
commands = {
    "Breathing": "BREATHE",
    "Greeting": "GREET",
    "Idle": "STOP",
    "Playing": "HOLD"
}

# Defines a GET endpoint
# Think of @app.get as a way to define which request should be handled by the home() function and "/" as the format it should expect
# Essentially : If get request received with this format, execute home()
# @app.get("/") tells FastAPI to execute home when someone sends a GET request to the root URL (http://127.0.0.1:8000/)
# GET requests are typically used to retrieve data.
@app.get("/")
# Checks if backend is running
def home(): 
    return {"message": "Sprout backend running"} # Return Python dictionary 


# Defines a POST endpoint.
# Think of @app.post as a way to define which request should be handled by the change_mode() function and "/mode/{mode}" as the format it should expect
# Same thing as before : If post request received with this format, execute change_mode()
# @app.post("/mode/{mode}") tells FastAPI to execute change_mode when someone sends a POST request to /mode/{mode}
# POST requests are typically used to send data.
# The {mode} portion of the URL is a path parameter - can change
# FastAPI extracts that value and passes it to the change_mode() function as the mode argument.
@app.post("/mode/{mode}")
def change_mode(mode: str):
    if mode not in commands:
        return {"error": "Invalid mode"}

    command = commands[mode] # Looks up Arduino command associated with selected mode

    # For now, just print what would be sent to Arduino
    print("Sending to Arduino:", command)

    # Python returns a response: the selected mode and corresponding Arduino command as a Python dictionary.
    # FastAPI automatically converts this to JSON and sends it back to React.
    # Uvicorn automatically sends the response back to React.
    # React receives that response in fetch(), where response.json() converts the JSON into a JS object.
    return {"mode": mode, "command": command}
