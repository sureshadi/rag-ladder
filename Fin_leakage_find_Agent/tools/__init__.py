"""Invoice unit-price checking: does each invoice line match the price agreed in the contract?

These are the building blocks the agent's tools will call.
Contract items in Pinecone, which matching searches, live in ingestion/sync_contract_items.py.

Modules, in the order an invoice flows through them:
    extract   read an invoice or contract PDF into the models (an LLM does the reading)
    models    Contract, Invoice, LineMatch, LineResult, InvoiceReport (Pydantic, Decimal money)
    matching  invoice line -> contract item: SKU, OCR-tolerant SKU, fuzzy text, Pinecone + LLM judge
    units     unit names and conversions (box of 10 -> each, lb -> kg)
    pricing   the contract price on a date for a quantity (special rates, tiers, discounts)
    compare   one line's status: Match, Mismatch, No contract match or Needs review
    explain   plain-English explanations built only from a line's numbers
    report    the whole invoice: totals, flags, text and JSON output
    money     rounding and formatting of amounts
"""
