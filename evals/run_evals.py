"""Measure how well the agent does on the evaluation set.

Two scores:
  1. Field accuracy: for each field, how often the extracted value equals the truth.
  2. Routing accuracy: how often the invoice ends up where a careful clerk would
     put it (posted vs. needs_review). This is the number the business cares about.

    python -m evals.run_evals            # real Claude (needs ANTHROPIC_API_KEY)
    python -m evals.run_evals --offline  # uses the ground-truth fixtures (sanity check)
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from app.erp_client import ERPClient
from app.extractor import ClaudeExtractor, FixtureExtractor
from app.mock_erp import app as mock_erp_app
from app.models import Invoice
from app.pipeline import Pipeline
from app.store import Store

DATA = Path(__file__).parent / "data"
FIELDS = ["supplier_name", "supplier_vat_number", "invoice_number", "issue_date", "due_date",
          "subtotal", "vat_total", "total"]


def norm(v):
    if v is None:
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    s = str(v).strip()
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except Exception:
        return s.upper().replace(" ", "")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()

    extractor = FixtureExtractor() if args.offline else ClaudeExtractor()
    erp = ERPClient(base_url="http://mock", backoff=0, http=TestClient(mock_erp_app))
    pipeline = Pipeline(extractor, erp, Store(":memory:"))
    routing = json.loads((DATA / "expected_routing.json").read_text())

    correct = defaultdict(int)
    route_ok = 0
    by_scenario = defaultdict(lambda: [0, 0])
    mistakes = []
    pdfs = sorted(DATA.glob("invoice_*.pdf"))
    for pdf in pdfs:
        truth = Invoice.model_validate_json(pdf.with_suffix(".json").read_text())
        result = pipeline.process(pdf)
        got = result.invoice
        for f in FIELDS:
            if got is not None and norm(getattr(got, f)) == norm(getattr(truth, f)):
                correct[f] += 1
            elif got is not None:
                mistakes.append(f"{pdf.stem}.{f}: got {getattr(got, f)!r}, expected {getattr(truth, f)!r}")
        exp = routing[pdf.stem]
        actual = "posted" if result.status.value in ("posted", "failed") else result.status.value
        ok = actual == exp["expected"]
        route_ok += ok
        by_scenario[exp["scenario"]][0] += ok
        by_scenario[exp["scenario"]][1] += 1
        if not ok:
            mistakes.append(f"{pdf.stem}: routed {actual}, expected {exp['expected']} ({exp['scenario']})")

    n = len(pdfs)
    write_results(args.offline, n, correct, route_ok, by_scenario, mistakes)
    print(f"\nEvaluated {n} invoices\n")
    print("Field accuracy")
    for f in FIELDS:
        print(f"  {f:22s} {correct[f] / n:6.1%}")
    overall = sum(correct.values()) / (n * len(FIELDS))
    print(f"  {'OVERALL':22s} {overall:6.1%}\n")
    print(f"Routing accuracy: {route_ok / n:.1%}")
    for s, (ok, tot) in sorted(by_scenario.items()):
        print(f"  {s:12s} {ok}/{tot}")
    if mistakes:
        print("\nMistakes:")
        for m in mistakes[:40]:
            print("  -", m)


def write_results(offline, n, correct, route_ok, by_scenario, mistakes) -> None:
    """Save a markdown report next to the dataset so it can be committed and linked from the README."""
    from datetime import date
    from app.extractor import DEFAULT_MODEL
    mode = "offline (ground-truth fixtures, checks the rules only)" if offline else f"live, model `{DEFAULT_MODEL}`"
    lines = [f"# Evaluation results", "", f"Run on {date.today().isoformat()}, mode: {mode}, {n} invoices.", "",
             "| Field | Accuracy |", "|---|---|"]
    lines += [f"| {f} | {correct[f] / n:.1%} |" for f in FIELDS]
    lines += [f"| **Overall** | **{sum(correct.values()) / (n * len(FIELDS)):.1%}** |", "",
              f"**Routing accuracy: {route_ok / n:.1%}**", "", "| Scenario | Correctly routed |", "|---|---|"]
    lines += [f"| {s} | {ok}/{tot} |" for s, (ok, tot) in sorted(by_scenario.items())]
    lines += ["", "## Mistakes", ""] + ([f"- {m}" for m in mistakes] or ["None."])
    out = DATA.parent / ("RESULTS_offline.md" if offline else "RESULTS.md")
    out.write_text("\n".join(lines) + "\n")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
