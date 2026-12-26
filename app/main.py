"""HTTP API for the invoice agent.

Run (two terminals):
    uvicorn app.mock_erp:app --port 8001
    uvicorn app.main:app --port 8000
Then open http://localhost:8000/docs
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile

from .erp_client import ERPClient
from .extractor import ClaudeExtractor, FixtureExtractor
from .models import ProcessingResult, Status
from .pipeline import Pipeline
from .store import Store

app = FastAPI(title="Invoice Agent", description="LLM invoice extraction with validation and human review")

FIXTURES = Path(__file__).parent.parent / "evals" / "data"
extractor = FixtureExtractor(FIXTURES) if os.getenv("OFFLINE") == "1" else ClaudeExtractor()
pipeline = Pipeline(
    extractor=extractor,
    erp=ERPClient(base_url=os.getenv("ERP_URL", "http://localhost:8001")),
    store=Store(os.getenv("DB_PATH", "invoices.db")),
)


@app.post("/invoices", response_model=ProcessingResult)
async def upload_invoice(file: UploadFile):
    name = Path(file.filename or "upload.pdf").name
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(await file.read())
        return pipeline.process(path)


@app.get("/review", response_model=list[ProcessingResult])
def review_queue():
    return pipeline.store.by_status(Status.NEEDS_REVIEW)


@app.post("/review/{document_id}/approve", response_model=ProcessingResult)
def approve(document_id: str):
    try:
        return pipeline.approve(document_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@app.post("/review/{document_id}/reject", response_model=ProcessingResult)
def reject(document_id: str):
    try:
        return pipeline.reject(document_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
