"""Generate a synthetic evaluation set: invoice PDFs + the correct answers.

Each invoice_XXX.pdf has a matching invoice_XXX.json (ground truth) and an entry
in expected_routing.json saying whether a careful accounts-payable clerk would
post it or send it for review.

Some invoices are deliberately messy: Portuguese date formats, thousands
separators, wrong totals, invalid NIFs, duplicates, mixed VAT rates.

    python -m evals.generate_invoices
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).parent / "data"
SUPPLIERS = ["Papelaria Central Lda", "TecnoServ SA", "Limpezas Tejo Unipessoal",
             "Café Aurora", "CloudNet Portugal", "Gráfica Lusitana", "Transportes Norte Lda",
             "Consultoria Atlântica"]
ITEMS = [("Resmas de papel A4", 23), ("Licença software anual", 23), ("Serviço de limpeza", 23),
         ("Refeições", 13), ("Livros técnicos", 6), ("Transporte de mercadorias", 23),
         ("Consultoria (horas)", 23), ("Impressão de folhetos", 23)]
CENT = Decimal("0.01")


def make_nif(rng: random.Random, valid: bool = True) -> str:
    digits = [rng.choice([5, 5, 2])] + [rng.randint(0, 9) for _ in range(7)]
    total = sum(d * w for d, w in zip(digits, range(9, 1, -1)))
    check = 11 - total % 11
    check = 0 if check >= 10 else check
    if not valid:
        check = (check + 1) % 10
    return "".join(map(str, digits)) + str(check)


def money(x: Decimal, pt_format: bool) -> str:
    s = f"{x:,.2f}"
    if pt_format:  # 1.234,56
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def build(idx: int, rng: random.Random, seen: list[tuple[str, str]]) -> tuple[dict, str, str]:
    scenario = rng.choices(
        ["clean", "pt_format", "bad_total", "bad_nif", "duplicate", "multi_rate"],
        weights=[5, 4, 2, 2, 1, 3])[0]
    if scenario == "duplicate" and not seen:
        scenario = "clean"

    supplier = rng.choice(SUPPLIERS)
    nif = make_nif(rng, valid=scenario != "bad_nif")
    number = f"FT {2026}/{rng.randint(100, 9999)}"
    if scenario == "duplicate":
        supplier, nif_and_number = seen[rng.randrange(len(seen))]
        nif, number = nif_and_number.split("|")
    issue = date(2026, rng.randint(1, 11), rng.randint(1, 28))
    due = issue + timedelta(days=rng.choice([15, 30, 60]))

    n_lines = rng.randint(1, 4)
    pool = ITEMS if scenario == "multi_rate" else [i for i in ITEMS if i[1] == 23]
    lines = []
    for _ in range(n_lines):
        desc, rate = rng.choice(pool)
        qty = Decimal(rng.randint(1, 20))
        price = (Decimal(rng.randint(500, 250000)) / 100).quantize(CENT)
        lines.append({"description": desc, "quantity": qty, "unit_price": price, "vat_rate": Decimal(rate)})
    subtotal = sum(l["quantity"] * l["unit_price"] for l in lines).quantize(CENT)
    vat = sum(l["quantity"] * l["unit_price"] * l["vat_rate"] / 100 for l in lines).quantize(CENT, ROUND_HALF_UP)
    total = subtotal + vat
    printed_total = total + Decimal("10.00") if scenario == "bad_total" else total

    truth = {
        "supplier_name": supplier, "supplier_vat_number": f"PT{nif}", "invoice_number": number,
        "issue_date": issue.isoformat(), "due_date": due.isoformat(), "currency": "EUR",
        "line_items": [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in l.items()} for l in lines],
        "subtotal": str(subtotal), "vat_total": str(vat), "total": str(printed_total), "confidence": 1.0,
    }
    expected = "posted" if scenario in ("clean", "pt_format", "multi_rate") else "needs_review"
    if scenario not in ("duplicate", "bad_nif"):
        seen.append((supplier, f"{nif}|{number}"))
    pt = scenario == "pt_format" or rng.random() < 0.3
    render_pdf(OUT / f"invoice_{idx:03d}.pdf", truth, lines, subtotal, vat, printed_total, pt)
    return truth, expected, scenario


def render_pdf(path: Path, t: dict, lines, subtotal, vat, total, pt: bool) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    fmt_date = (lambda d: date.fromisoformat(d).strftime("%d/%m/%Y")) if pt else (lambda d: d)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, h - 60, t["supplier_name"])
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 78, f"NIF: {t['supplier_vat_number']}")
    c.drawString(50, h - 92, "Rua das Flores 12, 1200-000 Lisboa")
    c.setFont("Helvetica-Bold", 13)
    c.drawString(350, h - 60, "FATURA" if pt else "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawString(350, h - 78, f"N.º {t['invoice_number']}")
    c.drawString(350, h - 92, f"Data: {fmt_date(t['issue_date'])}")
    c.drawString(350, h - 106, f"Vencimento: {fmt_date(t['due_date'])}")
    y = h - 160
    c.setFont("Helvetica-Bold", 10)
    for x, label in [(50, "Descrição"), (300, "Qtd"), (350, "Preço unit."), (440, "IVA"), (490, "Total")]:
        c.drawString(x, y, label)
    c.setFont("Helvetica", 10)
    for l in lines:
        y -= 18
        c.drawString(50, y, l["description"])
        c.drawString(300, y, str(l["quantity"]))
        c.drawString(350, y, money(l["unit_price"], pt))
        c.drawString(440, y, f"{l['vat_rate']}%")
        c.drawString(490, y, money(l["quantity"] * l["unit_price"], pt))
    y -= 40
    for label, val in [("Subtotal", subtotal), ("IVA", vat), ("TOTAL", total)]:
        c.drawString(380, y, label)
        c.drawRightString(540, y, f"{money(val, pt)} €")
        y -= 16
    c.save()


def main(n: int = 30, seed: int = 7) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    seen: list[tuple[str, str]] = []
    routing = {}
    for i in range(1, n + 1):
        truth, expected, scenario = build(i, rng, seen)
        (OUT / f"invoice_{i:03d}.json").write_text(json.dumps(truth, indent=2, ensure_ascii=False))
        routing[f"invoice_{i:03d}"] = {"expected": expected, "scenario": scenario}
    (OUT / "expected_routing.json").write_text(json.dumps(routing, indent=2))
    print(f"Wrote {n} invoices to {OUT}")


if __name__ == "__main__":
    main()
