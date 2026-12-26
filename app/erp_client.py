"""Client for the (mock) ERP / accounting API.

Shows the integration habits FDE roles ask about: idempotency keys, retries
with exponential backoff on transient errors, and no retries on client errors.
"""
from __future__ import annotations

import time

import httpx

from .models import Invoice

RETRYABLE = {429, 500, 502, 503, 504}


class ERPError(Exception):
    pass


class ERPClient:
    def __init__(self, base_url: str, api_key: str = "demo-key", max_retries: int = 4,
                 backoff: float = 0.5, http: httpx.Client | None = None):
        self.http = http or httpx.Client(base_url=base_url, timeout=10)
        self.api_key = api_key
        self.max_retries = max_retries
        self.backoff = backoff

    def post_invoice(self, inv: Invoice, idempotency_key: str) -> str:
        """Create a payable in the ERP. Returns the ERP reference.

        The same idempotency_key always produces the same result, so a retry after a
        timeout can never create a duplicate payable.
        """
        payload = inv.model_dump(mode="json", exclude={"confidence"})
        headers = {"Authorization": f"Bearer {self.api_key}", "Idempotency-Key": idempotency_key}
        last_error = ""
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.http.post("/payables", json=payload, headers=headers)
            except httpx.TransportError as exc:  # timeouts, connection resets
                last_error = f"network error: {exc}"
            else:
                if resp.status_code in (200, 201):
                    return resp.json()["id"]
                if resp.status_code not in RETRYABLE:
                    raise ERPError(f"ERP rejected invoice ({resp.status_code}): {resp.text}")
                last_error = f"HTTP {resp.status_code}"
            if attempt < self.max_retries:
                time.sleep(self.backoff * 2**attempt)
        raise ERPError(f"ERP unavailable after {self.max_retries + 1} attempts ({last_error})")
