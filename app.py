from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()


@app.get("/")
def serve_ui():
    return FileResponse("index.html")

