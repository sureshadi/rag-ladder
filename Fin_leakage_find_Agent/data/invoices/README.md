# Invoices

Two monthly Nimbus Wireless phone bills, checked against the Nimbus agreement
(`../contracts/Nimbus_Wireless_Acme_Agreement.pdf`, price list `../contracts/nimbus.json`).

For each bill:

- `<name>.pdf`: the bill as received.
- `<name>.json`: the bill typed in from the PDF, so it can be checked without an LLM reading it.
- `<name>.matches.json`: hand-written labels saying which contract item each line is, so
  `python -m app.cli check ... --matches` runs offline and gives the same result every time.
- `expected.json`: the result worked out by hand for every line (status, reason codes, dollar
  difference) and for the bill (counts, overbilled, underbilled, held for review, not in contract).
  `tests/tools/test_sample_invoices.py` checks the engine against it, and checks that every figure
  in the JSON is printed in the PDF.

Run one:

```bash
python -m app.cli check data/invoices/Nimbus_Invoice_2027-09_noncompliant.json --contract data/contracts/nimbus.json \
    --matches data/invoices/Nimbus_Invoice_2027-09_noncompliant.matches.json
```

## Nimbus_Invoice_2027-03_compliant: March, month 3

Expected: **3 Match**, no alerts.

| Line | Charge | Contract | Result |
|---|---|---|---|
| L1 | 150 lines at $45.00 | $45.00 per line per month | Match |
| L2 | Device credit, 150 lines at -$12.50 | $300 per line as 24 monthly credits of $12.50 | Match |
| L3 | International calls, 120 minutes at $0.25 | $0.25 per minute | Match |

Tax is charged on the service only, as the contract says.

## Nimbus_Invoice_2027-09_noncompliant: September, month 9

Expected: **1 Match, 2 Mismatch, 4 No contract match**: $355.50 overbilled, $1,498.50 not in contract.

| Line | Charge | Contract | Result |
|---|---|---|---|
| L1 | 150 lines at $47.25 ("new rate effective September 1") | $45.00, fixed for the first 12 months | Mismatch: $337.50 overbilled |
| L2 | Device credit, 150 lines at -$12.50 | $12.50 per line per month | Match |
| L3 | Early termination fee, 3 lines at $200 | No price list item | No contract match |
| L4 | Hotspot overage, 42 GB at $10 | No price list item | No contract match |
| L5 | International calls, 120 minutes at $0.40 | $0.25 per minute | Mismatch: $18.00 overbilled |
| L6 | Network maintenance fee, 150 lines at $2.99 | No price list item | No contract match |
| L7 | Late payment charge, $30 | No price list item | No contract match |

The four charges with no contract price go to a person, and reading the agreement shows none
should be paid as billed:

- **L3:** Acme may reduce lines by up to 10% a year without a fee, so cancelling 3 of 150 is free.
  Even if a fee applied, the agreement's formula gives $128, not $200.
- **L4:** the agreement slows hotspot data past 30 GB; it does not charge for it.
- **L6:** the agreement lists no maintenance fee.
- **L7:** a late fee on the August invoice, which is not yet overdue.

The bill's total is the current charges, $7,361.44. The $2,000 past-due balance in "Total amount
due" is carried over from August, not a charge on this bill.

## Not checked yet

- **Tax on an overcharge:** the September tax includes $28.69 on the raised line rate. Tax is not
  recomputed.
- **Fees from a formula and capped increases:** for example the early termination formula and the
  increases allowed after month 12. Lines like these show as not in contract.
- **Credits missing from a bill:** only credit lines on the bill are checked, so a credit missing
  altogether is not noticed.
