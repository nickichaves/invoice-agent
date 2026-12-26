"""A tiny fake ERP so the project runs end to end without a real accounting system.

It randomly fails some requests (FAILURE_RATE) so the retry logic is exercised,
and it honours Idempotency-Key like Stripe does.

Run:  uvicorn app.mock_erp:app --port 8001
"""
from __future__ import annotations

import os
import random
import uuid

from fastapi import FastAPI, Header, HTTPException

FAILURE_RATE = float(os.getenv("MOCK_ERP_FAILURE_RATE", "0.2"))

app = FastAPI(title="Mock ERP")
_by_key: dict[str, dict] = {}


@app.post("/payables", status_code=201)
def create_payable(payload: dict, idempotency_key: str = Header(...),
                   authorization: str = Header(...)):
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing token")
    if idempotency_key in _by_key:
        return _by_key[idempotency_key]
    if random.random() < FAILURE_RATE:
        raise HTTPException(503, "temporarily unavailable")
    if not payload.get("invoice_number"):
        raise HTTPException(422, "invoice_number is required")
    record = {"id": f"PAY-{uuid.uuid4().hex[:8].upper()}", **payload}
    _by_key[idempotency_key] = record
    return record


@app.get("/payables")
def list_payables():
    return list(_by_key.values())
