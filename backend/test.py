
from fastapi import FastAPI

app = FastAPI()

commands = {
    "Breathing": "BREATHE",
    "Greeting": "GREET",
    "Idle": "STOP",
    "Playing": "HOLD"
}


@app.get("/")
def home():
    return {"message": "Sprout backend running"}


@app.post("/mode/{mode}")
def change_mode(mode: str):
    if mode not in commands:
        return {"error": "Invalid mode"}

    command = commands[mode]

    # For now, just print what would be sent to Arduino
    print("Sending to Arduino:", command)

    return {"mode": mode, "command": command}
