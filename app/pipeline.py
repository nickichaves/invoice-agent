"""The end-to-end flow: extract -> validate -> post to ERP or park for review."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .erp_client import ERPClient, ERPError
from .extractor import Extractor
from .models import Issue, ProcessingResult, Status
from .store import Store
from .validator import duplicate_key, validate


def document_id_for(path: Path) -> str:
    """Content hash: uploading the same file twice gives the same id."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


class Pipeline:
    def __init__(self, extractor: Extractor, erp: ERPClient, store: Store):
        self.extractor = extractor
        self.erp = erp
        self.store = store

    def process(self, path: Path) -> ProcessingResult:
        doc_id = document_id_for(path)
        if existing := self.store.get(doc_id):
            return existing  # same file uploaded again: nothing new to do

        try:
            invoice = self.extractor.extract(path)
        except Exception as exc:  # unreadable file, model error, schema mismatch
            result = ProcessingResult(document_id=doc_id, status=Status.NEEDS_REVIEW,
                                      issues=[Issue(code="extraction_failed", message=str(exc))])
            self.store.save(result, None)
            return result

        key = duplicate_key(invoice)
        issues = validate(invoice, self.store.seen_keys())
        if any(i.blocking for i in issues):
            result = ProcessingResult(document_id=doc_id, status=Status.NEEDS_REVIEW,
                                      invoice=invoice, issues=issues)
            self.store.save(result, key)
            return result

        result = self._post(doc_id, invoice, issues)
        self.store.save(result, key)
        return result

    def approve(self, document_id: str) -> ProcessingResult:
        """A human checked a parked invoice and says it is fine: post it."""
        result = self.store.get(document_id)
        if result is None or result.status != Status.NEEDS_REVIEW or result.invoice is None:
            raise ValueError("Nothing to approve for this document")
        result = self._post(document_id, result.invoice, result.issues)
        self.store.save(result, duplicate_key(result.invoice))
        return result

    def reject(self, document_id: str) -> ProcessingResult:
        result = self.store.get(document_id)
        if result is None:
            raise ValueError("Unknown document")
        result.status = Status.REJECTED
        self.store.save(result, duplicate_key(result.invoice) if result.invoice else None)
        return result

    def _post(self, doc_id: str, invoice, issues: list[Issue]) -> ProcessingResult:
        try:
            ref = self.erp.post_invoice(invoice, idempotency_key=doc_id)
        except ERPError as exc:
            return ProcessingResult(document_id=doc_id, status=Status.FAILED, invoice=invoice,
                                    issues=issues + [Issue(code="erp_error", message=str(exc))])
        return ProcessingResult(document_id=doc_id, status=Status.POSTED, invoice=invoice,
                                issues=issues, erp_reference=ref)
