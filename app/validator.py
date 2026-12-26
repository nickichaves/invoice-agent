"""Business rules that decide whether an extracted invoice is safe to post.

The LLM reads the document; deterministic code checks the result. Anything that
fails a blocking check goes to a human instead of the ERP.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from .models import Invoice, Issue

TOLERANCE = Decimal("0.02")  # rounding differences of up to 2 cents are fine
VALID_PT_VAT_RATES = {Decimal("0"), Decimal("6"), Decimal("13"), Decimal("23")}
CONFIDENCE_THRESHOLD = 0.8


def _pt_nif_is_valid(nif: str) -> bool:
    """Portuguese NIF check digit (mod 11)."""
    if not re.fullmatch(r"\d{9}", nif):
        return False
    total = sum(int(d) * w for d, w in zip(nif[:8], range(9, 1, -1)))
    check = 11 - total % 11
    check = 0 if check >= 10 else check
    return check == int(nif[8])


def check_vat_number(vat: str | None) -> list[Issue]:
    if not vat:
        return [Issue(code="missing_vat_number", message="Supplier VAT number not found")]
    cleaned = re.sub(r"[\s.-]", "", vat).upper()
    if cleaned.startswith("PT") or re.fullmatch(r"\d{9}", cleaned):
        nif = cleaned.removeprefix("PT")
        if not _pt_nif_is_valid(nif):
            return [Issue(code="invalid_vat_number", message=f"Portuguese NIF {vat} fails check digit")]
        return []
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{2,12}", cleaned):
        return [Issue(code="invalid_vat_number", message=f"VAT number {vat} has an unexpected format")]
    return []


def check_totals(inv: Invoice) -> list[Issue]:
    issues: list[Issue] = []
    if abs(inv.subtotal + inv.vat_total - inv.total) > TOLERANCE:
        issues.append(Issue(code="total_mismatch",
                            message=f"subtotal {inv.subtotal} + VAT {inv.vat_total} != total {inv.total}"))
    if inv.line_items:
        lines = sum(li.quantity * li.unit_price for li in inv.line_items)
        if abs(lines - inv.subtotal) > TOLERANCE:
            issues.append(Issue(code="lines_mismatch",
                                message=f"line items add up to {lines}, subtotal says {inv.subtotal}"))
        vat = sum(li.quantity * li.unit_price * li.vat_rate / 100 for li in inv.line_items)
        if abs(vat - inv.vat_total) > TOLERANCE * max(1, len(inv.line_items)):
            issues.append(Issue(code="vat_mismatch",
                                message=f"VAT from lines is {vat:.2f}, invoice says {inv.vat_total}"))
        for li in inv.line_items:
            if li.vat_rate not in VALID_PT_VAT_RATES:
                issues.append(Issue(code="unusual_vat_rate", blocking=False,
                                    message=f"VAT rate {li.vat_rate}% is not a standard Portuguese rate"))
    return issues


def check_dates(inv: Invoice, today: date | None = None) -> list[Issue]:
    today = today or date.today()
    issues: list[Issue] = []
    if inv.issue_date > today + timedelta(days=1):
        issues.append(Issue(code="future_date", message=f"Issue date {inv.issue_date} is in the future"))
    if inv.due_date and inv.due_date < inv.issue_date:
        issues.append(Issue(code="due_before_issue", message="Due date is before issue date"))
    return issues


def validate(inv: Invoice, seen_keys: set[str], today: date | None = None) -> list[Issue]:
    issues = check_vat_number(inv.supplier_vat_number) + check_totals(inv) + check_dates(inv, today)
    if duplicate_key(inv) in seen_keys:
        issues.append(Issue(code="duplicate", message="This supplier + invoice number was already processed"))
    if inv.confidence < CONFIDENCE_THRESHOLD:
        issues.append(Issue(code="low_confidence",
                            message=f"Model confidence {inv.confidence:.2f} below {CONFIDENCE_THRESHOLD}"))
    return issues


def duplicate_key(inv: Invoice) -> str:
    supplier = re.sub(r"\W", "", (inv.supplier_vat_number or inv.supplier_name)).upper()
    return f"{supplier}:{inv.invoice_number.strip().upper()}"
