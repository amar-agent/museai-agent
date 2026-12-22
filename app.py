import os
from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()


@app.get("/")
def health_check():
    return {"status": "ok"}


@app.get("/ui")
def serve_ui():
    file_path = os.path.join(os.path.dirname(__file__), "index.html")
    return FileResponse(file_path)
