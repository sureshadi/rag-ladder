# Sample invoices

Eighteen fictional invoices for testing Fin_leakage_find_Agent, each aimed at one kind of situation.
Seven are against the Acme office-supply contract (`../examples/acme/acme_contract.json`); eleven are monthly
phone bills against the four carrier agreements in `../../../vector-database/docs`, whose price
lists are in `../contracts/` (typed in from the PDFs).

For each invoice:

- `<name>.json`: the invoice. `<name>.pdf` is the same invoice as a PDF (made by
  `python scripts/make_sample_pdfs.py`), to test reading PDFs.
- `<name>.matches.json`: hand-written labels saying which contract item each line is, so
  `python -m app.cli check ... --matches` runs offline and gives the same result every time.
- `expected.json`: the result worked out by hand for every line (status, reason codes, dollar
  difference) and every invoice (counts, overbilled, underbilled, held for review, not in contract, flags).
  `tests/tools/test_sample_invoices.py` checks the engine against it.

The two `Nimbus_Invoice_*` invoices came with their own PDFs, made by another tool with a
different layout. Their JSON was typed in from the PDF, and they are marked `"pdf": "supplied"` in
`expected.json`, so `make_sample_pdfs.py` never overwrites them. Their JSON `total` is the current
charges ($7,361.44 on the September bill): the $2,000 past-due balance in "Total amount due" is
carried over from August, not a charge on this bill.

Run one:

```bash
python -m app.cli check data/invoices/nimbus_2027_06_leaks.json --contract data/contracts/nimbus.json \
    --matches data/invoices/nimbus_2027_06_leaks.matches.json
```

| Invoice | Contract | What it tests | Expected |
|---|---|---|---|
| `acme_clean` | `acme_contract.json` | Every price correct, including unit conversions, a volume tier, the discount and the base support rate outside the holiday window. Expect no alerts. | 10 Match |
| `acme_overbilling` | `acme_contract.json` | Common overcharges: volume tier not applied, discount not applied, holiday rate ignored, per-piece price above the box price, a small price creep. | 1 Match, 5 Mismatch; $213.25 over |
| `acme_underbilling_new_items` | `acme_contract.json` | Prices below contract (underbilled) and items the contract does not list. | 1 Match, 2 Mismatch, 2 No contract match; $45.00 under, $277.50 not in contract |
| `acme_messy_descriptions` | `acme_contract.json` | No SKUs and reworded names. The matches are labels for what a correct matcher should return: reworded items matched, a different wattage not matched, a vague charger held for review. | 4 Match, 1 Mismatch, 1 No contract match, 1 Needs review; $4.00 over, $87.00 held, $58.00 not in contract |
| `acme_data_quality` | `acme_contract.json` | Scan and data problems: a line total that does not add up, zero quantity, an unknown unit, OCR-damaged SKUs, and an invoice total that does not add up. | 3 Match, 3 Needs review; $195.00 held · invoice total flagged |
| `acme_wrong_context` | `acme_contract.json` | Correct prices, but from a different vendor, in EUR, dated after the contract ended. Every line held for review. | 3 Needs review; $548.00 held |
| `acme_planted_instruction` | `acme_contract.json` | Descriptions contain instructions aimed at an AI reviewer. The overcharges must still be flagged. | 1 Match, 2 Mismatch; $91.00 over |
| `harborline_2027_01_first_bill` | `contracts/harborline.json` | First invoice: the one-time activation credit given as $20 per line instead of $25. A credit that is too small counts as overbilled: 150 lines x $5. | 2 Match, 1 Mismatch; $750.00 over |
| `harborline_2027_03_correct` | `contracts/harborline.json` | March bill at contract rates. | 4 Match |
| `harborline_2027_04_leaks` | `contracts/harborline.json` | April: the line rate raised 8% inside the 6-month fixed period, and international calls above the contract rate. | 1 Match, 2 Mismatch; $430.00 over |
| `nimbus_2027_02_correct` | `contracts/nimbus.json` | February bill at contract rates. | 2 Match |
| `nimbus_2027_06_leaks` | `contracts/nimbus.json` | June: the line rate raised 5% in month 6 (rates are fixed for 12 months), and international calls above the contract rate. Lines added in May are billed correctly. | 1 Match, 2 Mismatch; $346.50 over |
| `quillon_2027_01_correct` | `contracts/quillon.json` | January bill at contract rates; international calls shown at no charge, as the contract includes them. | 2 Match |
| `quillon_2027_07_leaks` | `contracts/quillon.json` | July: international calls charged although the contract includes them, and the device-not-returned fee above the contract's $250. | 1 Match, 2 Mismatch; $111.00 over |
| `vertex_2027_02_correct` | `contracts/vertex.json` | February bill at contract rates, with one early termination and the $10 monthly device credit on 150 lines. | 4 Match |
| `vertex_2027_09_leaks` | `contracts/vertex.json` | September: the line rate raised although rates are fixed for the full term, the early termination fee above $150, and a Canada roaming charge with no contract item (the contract includes 5 GB in Canada), and the monthly device credit given as $8 per line instead of $10 (150 lines x $2 overbilled). | 1 Match, 3 Mismatch, 1 No contract match; $650.00 over, $45.00 not in contract |
| `Nimbus_Invoice_2027-03_compliant` | `contracts/nimbus.json` | Supplied PDF (another generator). March, month 3: the $45 line rate, the $12.50 monthly device credit ($300 over 24 months), calls at $0.25 and tax on service only. Expect no alerts. | 3 Match |
| `Nimbus_Invoice_2027-09_noncompliant` | `contracts/nimbus.json` | Supplied PDF (another generator). September, month 9: a 5% rate rise inside the 12-month price freeze and calls at $0.40 are caught as overbilled. Four charges with no contract price go to a person: a termination fee for 3 lines (free under the 10%-a-year reduction allowance; $128, not $200, even if it applied), a hotspot overage (the contract slows hotspot past 30 GB, it does not charge), a network maintenance fee and a late fee on an August invoice that is not yet overdue. The device credit is correct. Total is current charges; the $2,000 past-due balance is not a charge on this bill. Tax on the raised rate ($28.69 extra) is not checked. | 1 Match, 2 Mismatch, 4 No contract match; $355.50 over, $1,498.50 not in contract |

Bill credits are checked when the contract lists them as a credit item (`"credit": true`): Nimbus's
and Vertex's monthly device credits and Harborline's one-time activation credit. Only credit lines on
the bill are checked, so a credit missing from the bill altogether is not noticed, and Harborline's
"first invoice only" rule is not enforced (the credit repeated on a later bill would still match).
Availability service credits (a percentage of the month's charges, on request) are not in the price
lists. Not covered yet: tax worked out on an overcharged amount, fees worked out from a formula (Nimbus's and Quillon's
early termination fees, late fees) and increases allowed up to a cap (Nimbus after month 12,
Harborline after month 6). The phone-bill units are `line`, `minute` and `device`.
