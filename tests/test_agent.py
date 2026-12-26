from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.erp_client import ERPClient, ERPError
from app.extractor import FixtureExtractor
from app.mock_erp import app as mock_erp_app
from app.models import Invoice, LineItem, Status
from app.pipeline import Pipeline
from app.store import Store
from app.validator import check_vat_number, validate

DATA = Path(__file__).parent.parent / "evals" / "data"


def make_invoice(**overrides) -> Invoice:
    base = dict(
        supplier_name="TecnoServ SA", supplier_vat_number="PT503504564", invoice_number="FT 2026/1",
        issue_date=date(2026, 3, 1), due_date=date(2026, 3, 31),
        line_items=[LineItem(description="Licença", quantity=Decimal("2"), unit_price=Decimal("100"),
                             vat_rate=Decimal("23"))],
        subtotal=Decimal("200"), vat_total=Decimal("46"), total=Decimal("246"), confidence=0.95,
    )
    base.update(overrides)
    return Invoice(**base)


def test_valid_invoice_has_no_issues():
    assert validate(make_invoice(), set(), today=date(2026, 12, 1)) == []


@pytest.mark.parametrize("nif,ok", [("PT503504564", True), ("503504564", True), ("PT503504565", False)])
def test_portuguese_nif_check_digit(nif, ok):
    assert (check_vat_number(nif) == []) is ok


def test_total_mismatch_is_blocking():
    issues = validate(make_invoice(total=Decimal("250")), set(), today=date(2026, 12, 1))
    assert any(i.code == "total_mismatch" and i.blocking for i in issues)


def test_low_confidence_goes_to_review():
    issues = validate(make_invoice(confidence=0.5), set(), today=date(2026, 12, 1))
    assert any(i.code == "low_confidence" for i in issues)


def test_retries_transient_errors_then_succeeds():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503)
        return httpx.Response(201, json={"id": "PAY-1"})

    client = ERPClient("http://erp", backoff=0, http=httpx.Client(transport=httpx.MockTransport(handler),
                                                                  base_url="http://erp"))
    assert client.post_invoice(make_invoice(), "key-1") == "PAY-1"
    assert calls["n"] == 3


def test_does_not_retry_client_errors():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(422, json={"detail": "bad"})

    client = ERPClient("http://erp", backoff=0, http=httpx.Client(transport=httpx.MockTransport(handler),
                                                                  base_url="http://erp"))
    with pytest.raises(ERPError):
        client.post_invoice(make_invoice(), "key-1")
    assert calls["n"] == 1


def test_idempotency_key_prevents_duplicate_payables():
    http = TestClient(mock_erp_app)
    client = ERPClient("http://mock", backoff=0, max_retries=10, http=http)
    first = client.post_invoice(make_invoice(), "same-key")
    second = client.post_invoice(make_invoice(), "same-key")
    assert first == second


def test_pipeline_end_to_end_and_reupload_is_noop(tmp_path):
    pipeline = Pipeline(FixtureExtractor(),
                        ERPClient("http://mock", backoff=0, max_retries=10, http=TestClient(mock_erp_app)),
                        Store(tmp_path / "t.db"))
    pdf = DATA / "invoice_001.pdf"
    first = pipeline.process(pdf)
    again = pipeline.process(pdf)
    assert first.document_id == again.document_id
    assert first.status == again.status


def test_human_can_approve_parked_invoice(tmp_path):
    pipeline = Pipeline(FixtureExtractor(),
                        ERPClient("http://mock", backoff=0, max_retries=10, http=TestClient(mock_erp_app)),
                        Store(tmp_path / "t.db"))
    parked = [p for p in sorted(DATA.glob("invoice_*.pdf"))
              if pipeline.process(p).status == Status.NEEDS_REVIEW]
    assert parked, "eval set should contain invoices that need review"
    doc_id = pipeline.store.by_status(Status.NEEDS_REVIEW)[0].document_id
    assert pipeline.approve(doc_id).status == Status.POSTED
