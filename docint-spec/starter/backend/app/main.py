from fastapi import FastAPI

from app.ingestion import SUPPORTED_EXTENSIONS

app = FastAPI(title="Document Intelligence API", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok", "supported_extensions": SUPPORTED_EXTENSIONS}
