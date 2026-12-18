from fastapi import FastAPI

app = FastAPI(title="MuseAI Agent")


@app.get("/")
def health_check():
    return {"status": "ok"}
