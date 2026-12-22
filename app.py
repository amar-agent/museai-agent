from fastapi.responses import FileResponse

app = FastAPI()


@app.get("/")
def health_check():
    return {"status": "ok"}


@app.get("/ui")
def serve_ui():
    return FileResponse("index.html")

