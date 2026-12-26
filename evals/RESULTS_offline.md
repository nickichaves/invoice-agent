# Evaluation results

Run on 2026-12-26, mode: offline (ground-truth fixtures, checks the rules only), 30 invoices.

| Field | Accuracy |
|---|---|
| supplier_name | 100.0% |
| supplier_vat_number | 100.0% |
| invoice_number | 100.0% |
| issue_date | 100.0% |
| due_date | 100.0% |
| subtotal | 100.0% |
| vat_total | 100.0% |
| total | 100.0% |
| **Overall** | **100.0%** |

**Routing accuracy: 100.0%**

| Scenario | Correctly routed |
|---|---|
| bad_nif | 3/3 |
| bad_total | 4/4 |
| clean | 8/8 |
| duplicate | 1/1 |
| multi_rate | 9/9 |
| pt_format | 5/5 |

## Mistakes

None.
