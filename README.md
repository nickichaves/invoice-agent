# Invoice Agent: LLM invoice processing with validation and human review

An accounts-payable assistant that reads supplier invoices (PDF or photo), extracts the data with Claude, checks it with business rules, and posts it to an accounting system. Anything it isn't sure about goes to a human review queue instead.

Built as a portfolio project to show how I'd deploy an LLM into a real finance workflow, where a wrong number costs money.

## The problem

Small finance teams still type supplier invoices into their ERP by hand. Pure automation is risky: if a model misreads one digit, that's a wrong payment. The goal here is not "AI reads invoices". It's **"AI does the boring 80%, and humans only see the invoices that genuinely need them."**

## How it works

```
 upload ──► Claude extraction ──► validation rules ──► all checks pass? ──yes──► ERP API (retries + idempotency)
            (structured output)   (totals, VAT, NIF,        │
                                   dates, duplicates,       no
                                   confidence)              ▼
                                                     human review queue ──► approve / reject
```

1. **Extraction** (`app/extractor.py`): the document is sent to Claude, which is forced to call a `record_invoice` tool whose schema is the Pydantic `Invoice` model. That gives typed, validated output instead of free text to parse.
2. **Validation** (`app/validator.py`): deterministic checks the model can't skip:
   - subtotal + VAT = total, and line items add up (2-cent rounding tolerance)
   - Portuguese NIF check digit (mod 11)
   - standard Portuguese VAT rates (0/6/13/23%)
   - no future issue dates, and the due date comes after the issue date
   - duplicate detection (same supplier + invoice number)
   - the model's own confidence below a threshold sends the invoice to review
3. **Integration** (`app/erp_client.py`): posts to the ERP with
   - an **idempotency key** (a hash of the file), so a retry after a timeout can never create a double payment
   - **exponential backoff** on 429/5xx and network errors, and **no retry** on 4xx (retrying a bad request won't fix it)
4. **Human in the loop** (`app/main.py`): `GET /review` lists parked invoices with the reasons, and `POST /review/{id}/approve` or `/reject` resolves them.
5. **Mock ERP** (`app/mock_erp.py`): a fake accounting API that randomly fails 20% of requests, so the retry logic is actually exercised.

## Evaluation

`evals/` contains 30 synthetic Portuguese invoices with ground truth, including deliberately messy ones: `DD/MM/YYYY` dates, `1.234,56` number formats, mixed VAT rates, wrong totals, invalid NIFs and a duplicate.

Two metrics:
- **Field accuracy:** how often each extracted field matches the truth.
- **Routing accuracy:** how often an invoice ends up where a careful clerk would put it (posted vs. review). This is the one the business cares about.

```bash
python -m evals.generate_invoices      # create the dataset
python -m evals.run_evals --offline    # sanity check of the rules with perfect extraction
python -m evals.run_evals              # real run with Claude
```

### Results

| Metric | Score |
|---|---|
| Field accuracy (Claude) | _run `python -m evals.run_evals` and paste here_ |
| Routing accuracy (Claude) | _…_ |
| Routing accuracy with perfect extraction | 100% (the rules route all 30 correctly) |

_What I learned from the mistakes: (fill in after running, e.g. which fields failed and what I changed in the prompt or the rules)._

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env            # add your ANTHROPIC_API_KEY
uvicorn app.mock_erp:app --port 8001 &
uvicorn app.main:app --port 8000
# open http://localhost:8000/docs and upload a PDF from evals/data/
```

No API key? Run with `OFFLINE=1` to use the fixture extractor.

Tests: `python -m pytest -q`

## Design decisions

- **Why force a tool call instead of asking for JSON?** The schema is enforced by the API, so the output always parses into the model, and Pydantic catches type errors.
- **Why not trust the model's confidence alone?** LLMs are often confidently wrong. The arithmetic and NIF checks catch errors that confidence doesn't.
- **Why a content hash as the idempotency key?** If the same PDF is uploaded twice, or a request times out and is retried, the ERP still creates only one payable.
- **Why park instead of reject?** A false rejection costs a supplier relationship, and a human can fix a parked invoice in seconds.

## What I'd do next

- A real ERP/accounting connector (e.g. Stripe, Moloni, PHC or InvoiceXpress for the Portuguese market)
- Per-field confidence, and highlighting the source text in the review UI
- Learning from human corrections (which fields humans fix most often)
- A larger eval set with real scanned and photographed invoices
