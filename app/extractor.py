"""Turn an invoice document (PDF or image) into a structured Invoice using Claude.

We force Claude to call a single tool whose input schema is the Invoice model.
That gives us structured output we can validate with Pydantic, instead of
parsing free text.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Protocol

from .models import Invoice

DEFAULT_MODEL = os.getenv("INVOICE_AGENT_MODEL", "claude-sonnet-5-5")

SYSTEM_PROMPT = """You extract data from supplier invoices for an accounts-payable team.
Rules:
- Copy values exactly as printed. Never guess a value that is not on the document;
  use null for optional fields that are missing.
- Amounts are plain numbers without currency symbols or thousands separators.
- Dates are ISO format (YYYY-MM-DD). Portuguese invoices often use DD/MM/YYYY.
- vat_rate is a percentage (23 means 23%).
- Set confidence below 0.7 if the document is blurry, handwritten, partly cut off,
  or if you had to interpret anything ambiguous."""

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class Extractor(Protocol):
    def extract(self, path: Path) -> Invoice: ...


def _document_block(path: Path) -> dict:
    media_type = MEDIA_TYPES.get(path.suffix.lower())
    if media_type is None:
        raise ValueError(f"Unsupported file type: {path.suffix}")
    data = base64.standard_b64encode(path.read_bytes()).decode()
    block_type = "document" if media_type == "application/pdf" else "image"
    return {"type": block_type, "source": {"type": "base64", "media_type": media_type, "data": data}}


class ClaudeExtractor:
    """Real extractor. Needs ANTHROPIC_API_KEY in the environment."""

    def __init__(self, model: str = DEFAULT_MODEL, client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model

    def extract(self, path: Path) -> Invoice:
        tool = {
            "name": "record_invoice",
            "description": "Record the fields extracted from the invoice.",
            "input_schema": Invoice.model_json_schema(),
        }
        response = self.client.messages.create(
            model=self.model,
            max_tokens=2048,
            system=SYSTEM_PROMPT,
            tools=[tool],
            tool_choice={"type": "tool", "name": "record_invoice"},
            messages=[
                {
                    "role": "user",
                    "content": [
                        _document_block(path),
                        {"type": "text", "text": "Extract this invoice."},
                    ],
                }
            ],
        )
        for block in response.content:
            if block.type == "tool_use":
                return Invoice.model_validate(block.input)
        raise RuntimeError("Model did not return structured invoice data")


class FixtureExtractor:
    """Offline extractor for tests and demos: reads a JSON file next to the document.

    invoice_001.pdf -> invoice_001.json. Lets the whole pipeline run without an API key.
    """

    def __init__(self, fixtures_dir: Path | None = None):
        self.fixtures_dir = fixtures_dir

    def extract(self, path: Path) -> Invoice:
        fixture = path.with_suffix(".json")
        if self.fixtures_dir is not None and not fixture.exists():
            fixture = self.fixtures_dir / fixture.name
        return Invoice.model_validate(json.loads(fixture.read_text()))
