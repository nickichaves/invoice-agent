"""Data models shared by the extractor, validator and pipeline."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str
    quantity: Decimal = Field(default=Decimal("1"))
    unit_price: Decimal
    vat_rate: Decimal = Field(description="VAT rate as a percentage, e.g. 23 for 23%")


class Invoice(BaseModel):
    """What we want the LLM to pull out of an invoice document."""

    supplier_name: str
    supplier_vat_number: str | None = Field(
        default=None, description="Supplier VAT/NIF number, including country prefix if shown"
    )
    invoice_number: str
    issue_date: date
    due_date: date | None = None
    currency: str = Field(default="EUR", description="ISO 4217 code")
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: Decimal = Field(description="Total before VAT")
    vat_total: Decimal
    total: Decimal = Field(description="Total including VAT")
    confidence: float = Field(
        ge=0, le=1, description="Model's own confidence that every field is correct (0-1)"
    )


class Status(str, Enum):
    POSTED = "posted"            # sent to the ERP automatically
    NEEDS_REVIEW = "needs_review"  # parked for a human
    REJECTED = "rejected"        # human rejected it
    FAILED = "failed"            # ERP kept failing after retries


class Issue(BaseModel):
    code: str
    message: str
    blocking: bool = True


class ProcessingResult(BaseModel):
    document_id: str
    status: Status
    invoice: Invoice | None = None
    issues: list[Issue] = Field(default_factory=list)
    erp_reference: str | None = None
