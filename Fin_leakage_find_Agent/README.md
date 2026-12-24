# Fin_leakage_find_Agent

Finds money leaking through vendor invoices that don't match their contracts: prices above the agreed rate, missed discounts and tiers, short credits, and charges the contract never mentions.

The agent is built in parts, one a week. Each part adds one layer and has its own section below.

| Part | What it adds | Code | Status |
|---|---|---|---|
| [1](#part-1-embeddings-and-rag-over-contracts) | Embeddings and RAG: contracts chunked into a vector database, then questions answered from them with citations | `ingestion/` | Done |
| [2](#part-2-tools-for-invoice-price-checking) | Tools: read an invoice, match each line to a contract item, check its price, report the leaks | `tools/` | Done |
| 3 | | | Planned |

## Setup

```bash
cd Fin_leakage_find_Agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # installs this folder's code (editable) and its dependencies
cp .env.example .env              # add OPENAI_API_KEY and PINECONE_API_KEY
```

The vector database is [Pinecone](https://app.pinecone.io), where the API key comes from. Its index, `rag-docs`, is created automatically on first use (serverless, aws us-east-1). OpenAI answers questions, reads PDFs and judges uncertain matches.

Run every command from this folder: the command line as `python -m app.cli …`, the chatbot with `python -m streamlit run app/streamlit_app.py`, and the tests with `python -m unittest`.

### Configuration

Besides the two keys, these settings can be changed in `.env` without touching the code. All are optional; `.env.example` lists them with their defaults, and `ingestion/config.py` reads them.

| Setting | Default | What it does |
|---|---|---|
| `OPENAI_MODELS` | `gpt-6.2-sol,gpt-6.2-astra` | Models offered in the chatbot dropdown and by `--model` |
| `OPENAI_MODEL` | `gpt-6.2-sol` | Default model; must be in `OPENAI_MODELS` |
| `RAG_TOP_K` | `4` | Chunks retrieved per question (1–10); `--k` and the chatbot slider override it |
| `RAG_HISTORY_TURNS` | `3` | Earlier question/answer pairs sent with a follow-up (`0` = none) |
| `CHUNK_SIZE` | `500` | Characters per chunk for non-contract files |
| `CHUNK_OVERLAP` | `50` | Characters shared by neighbouring chunks; must be smaller than `CHUNK_SIZE` |
| `PINECONE_INDEX` | `rag-docs` | Vector database index; a new name creates a new, empty index |
| `PINECONE_NAMESPACE` | `__default__` | Namespace inside the index for contract chunks, to keep separate sets of documents |
| `INVOICE_ITEMS_NAMESPACE` | `contract-items` | Namespace for contract line items used to match invoice lines (Part 2); must differ from `PINECONE_NAMESPACE` |
| `DOCS_DIR` | `data/contracts` | Default folder for `ingest`, `verify` and "Load sample docs": the four contract PDFs (the JSON price lists there are skipped); relative to this folder |

- **Re-ingest after changing chunking.** `CHUNK_SIZE` and `CHUNK_OVERLAP` only affect files uploaded afterwards; `verify` shows which stored files differ. Contracts are always one chunk per section.
- **Shell variables win.** A variable already set in the shell overrides `.env`.
- **Bad values stop the app.** For example `CHUNK_SIZE=big` prints `Bad setting in .env: CHUNK_SIZE must be a whole number, got 'big'`.
- **The tests ignore `.env` settings.** They always use the defaults.

## Project layout

```
Fin_leakage_find_Agent/
├── ingestion/      Part 1: contracts -> chunks in the vector database -> cited answers (and config.py)
├── tools/          Part 2: invoice price checking, the building blocks the agent's tools call
├── app/            How to run it: cli.py (command line) and streamlit_app.py (chatbot)
├── tests/          ingestion/ and tools/, one folder per part; fakes.py is an in-memory vector database
├── data/           examples/acme/, contracts/ (carrier agreement PDFs and their price lists), invoices/ (18 samples with expected results)
├── docs/           design.md (design and implementation), images/ (screenshots)
├── scripts/        make_sample_pdfs.py builds the sample PDFs from their JSON
├── pyproject.toml  Package definition, dependencies and the fin-leakage command
└── requirements.txt
```

---

## Part 1: Embeddings and RAG over contracts

Upload `.txt`, `.md` or PDF files, store their chunks in the vector database, and ask questions about them, either in a local browser chatbot or from the command line.

```
file ─► read ─► clean ─► chunk ─► vector database (it embeds the text: llama-text-embed-v2)
                           ├─ contract PDFs (numbered sections): one chunk per section
                           └─ everything else: 500-character chunks
question ─► vector database search (top k chunks) ─► OpenAI gpt-6.2-sol answers from them, citing [1], [2]...
```

### Code

| File | What it does |
|---|---|
| `ingestion/read_contracts.py` | **1. Read:** find files, get the text out of `.txt`, `.md` and `.pdf` |
| `ingestion/clean_contracts.py` | **2. Clean:** drop page boilerplate and blank lines, turn table rows into "Label: value" |
| `ingestion/chunk_contracts.py` | **3. Chunk:** one chunk per numbered contract section, else 500-character chunks |
| `ingestion/ingest_contracts.py` | **4. Ingest:** upload a file's chunks (replacing its previous version), verify, remove |
| `ingestion/vector_store.py` | The vector database: connect, upsert, delete, list, search |
| `ingestion/ask_contracts.py` | Retrieve the closest chunks, then have OpenAI answer from them, citing the passages |
| `ingestion/sync_contract_items.py` | Contract line items in their own namespace, searched by Part 2's matching |
| `ingestion/config.py` | Settings read from `.env`, with defaults and checks |

### How chunking and storage work

| Setting | Value |
|---|---|
| Chunking (contracts) | PDFs with numbered sections (`1. Term and Renewal`, ...): one chunk per top-level section, see `ingestion/chunk_contracts.py` |
| Chunking (other files) | `RecursiveCharacterTextSplitter`, 500 chars, 50 overlap (`CHUNK_SIZE`, `CHUNK_OVERLAP`), separators `["\n", ". ", " ", ""]` |
| Index | Vector database document index; field `chunk_text` with built-in embedding + full-text search |
| Contract record | `_id` = `<carrier>-s<NN>` (e.g. `nimbus-s06`); `chunk_text` (context line + section), `carrier`, `agreement_no`, `effective_date` (ISO), `file`, `section_number`, `section_title`, `page_start`, `page_end`, `text` |
| Other record | `_id` = `<file>#<n>`; `chunk_text`, `file`, `chunk`, and `page` for PDFs |
| Upload | batches of up to 96 chunks (the vector database's limit when it embeds the text) |

Contract chunks start with a context line such as `Nimbus Wireless – Section 6. Early Termination` so search knows which carrier a section belongs to. The page boilerplate is removed before splitting, sections crossing a page break stay whole, and Section 10 "Signatures" is skipped.

- **Re-uploading a file with the same name replaces it.** Matching chunk IDs are overwritten, and chunks the new version no longer has are deleted.
- **The vector database indexes uploads asynchronously.** The app waits until the newest chunk is searchable.
- **Deletes also take a few seconds to show up.**
- **File names must be unique.** Two different files with the same name replace each other.

### Run it

```bash
python -m app.cli ingest                     # upload the contract PDFs in data/contracts
python -m app.cli ingest notes.md report.pdf # upload specific files or folders
python -m app.cli ask "When is payment due?"
python -m app.cli ask                        # interactive mode
python -m app.cli ask --carrier nimbus "What is the early termination fee?"   # one carrier only
python -m app.cli verify                     # would ingest change any chunks? (uploads nothing)
python -m app.cli list                       # files stored in the vector database
python -m app.cli delete notes.md            # remove a file
```

**Verify:** `python -m app.cli verify [files or folders]` (default `data/contracts`) chunks each file locally and compares the chunk IDs with what the vector database stores. Each file is reported as `OK`, `DIFFERS` (with the IDs an ingest would add or remove), `NOT STORED` or `ERROR`. It exits with code 1 if anything differs, needs only `PINECONE_API_KEY`, and never writes to the vector database or calls an embedding model.

**Carrier filter:** `--carrier` (CLI) or the Carrier dropdown (chatbot) restricts the search to chunks whose `carrier` matches, using a metadata filter. Case is ignored in the CLI; an unknown name lists the valid carriers. Non-contract documents are excluded while a carrier is selected.

### Example runs

These are real runs against the four contracts in `data/contracts`, after `ingest`. The model's wording can differ slightly from run to run; the retrieved sources and scores stay the same. Each source line is shortened by the CLI.

#### 1. A question every contract answers

```bash
.venv/bin/python -m app.cli ask "when is the due date for payment"
```

```text
Payment is due within 30 days of the invoice date for all four providers. [1][2][3][4]

Sources:
  [1] Nimbus, Agreement NW-BSA-2027-0418, Section 5. Billing and Payment, pages 1–2 (score 0.414): Nimbus Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated invo...
  [2] Quillon, Agreement QW-ENT-2027-0201, Section 5. Billing and Payment, pages 1–2 (score 0.411): Quillon Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated inv...
  [3] Vertex, Agreement VM-EA-27-1093, Section 5. Billing and Payment, pages 1–2 (score 0.399): Vertex Mobile – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated invoic...
  [4] Harborline, Agreement HW-SMB-2027-0057, Section 5. Billing and Payment, pages 1–2 (score 0.380): Harborline Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated ...
```

The four retrieved chunks are the same section, "5. Billing and Payment", from each contract, so the answer covers all four carriers.

#### 2. When the default 4 chunks aren't enough

```bash
.venv/bin/python -m app.cli ask "provide me details of dispute resolution"
```

```text
**Quillon Wireless — general dispute resolution:** The parties must first try to resolve the dispute through 30 days of good-faith negotiation between executives. If the dispute remains unresolved, the agreement identifies the state and federal courts in New York County, New York. New York law governs the agreement. [4]

**Invoice disputes — Quillon, Nimbus, and Harborline:** Acme must dispute an invoice in writing within 60 days. Any undisputed amounts must still be paid on time. [1][2][3]

I couldn’t find general dispute-resolution terms for Nimbus or Harborline in the provided documents.

Sources:
  [1] Quillon, Agreement QW-ENT-2027-0201, Section 5. Billing and Payment, pages 1–2 (score 0.253): Quillon Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated inv...
  [2] Nimbus, Agreement NW-BSA-2027-0418, Section 5. Billing and Payment, pages 1–2 (score 0.240): Nimbus Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated invo...
  [3] Harborline, Agreement HW-SMB-2027-0057, Section 5. Billing and Payment, pages 1–2 (score 0.237): Harborline Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated ...
  [4] Quillon, Agreement QW-ENT-2027-0201, Section 9. General Terms, page 2 (score 0.237): Quillon Wireless – Section 9. General Terms 9. General Terms 9.1 Governing law. This Agreement is governed ...
```

Dispute terms are in each contract's "9. General Terms" section, but invoice disputes are also mentioned in "5. Billing and Payment". With the default `k` of 4, three of the slots go to Billing sections, and only Quillon's General Terms section is retrieved. The model says what it couldn't find rather than guessing. Examples 3 and 4 show two ways to fill the gap.

#### 3. Retrieving more chunks with `--k`

```bash
.venv/bin/python -m app.cli ask --k 8 "provide me details of dispute resolution"
```

```text
### Dispute resolution by provider

| Provider | Governing law | How disputes are resolved |
|---|---|---|
| **Quillon Wireless** | New York | The parties must first try to resolve the dispute through 30 days of good-faith negotiation between executives. The agreement specifies state and federal courts in New York County, New York. [4] |
| **Nimbus Wireless** | Texas | Binding arbitration in Dallas, Texas, under the AAA Commercial Arbitration Rules. Class actions are waived. [8] |
| **Harborline Wireless** | Ohio | Binding arbitration in Columbus, Ohio, under the AAA Commercial Arbitration Rules. Either party may use small claims court instead. [6] |
| **Vertex Mobile** | Washington | State and federal courts in King County, Washington. Either party may request mediation first. [7] |

**Invoice disputes:** All four agreements require Acme to dispute an invoice **in writing within 60 days**. Any undisputed amounts must still be paid on time. [1][2][3][5]

Sources:
  [1] Quillon, Agreement QW-ENT-2027-0201, Section 5. Billing and Payment, pages 1–2 (score 0.253): Quillon Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated inv...
  [2] Nimbus, Agreement NW-BSA-2027-0418, Section 5. Billing and Payment, pages 1–2 (score 0.240): Nimbus Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated invo...
  [3] Harborline, Agreement HW-SMB-2027-0057, Section 5. Billing and Payment, pages 1–2 (score 0.237): Harborline Wireless – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated ...
  [4] Quillon, Agreement QW-ENT-2027-0201, Section 9. General Terms, page 2 (score 0.237): Quillon Wireless – Section 9. General Terms 9. General Terms 9.1 Governing law. This Agreement is governed ...
  [5] Vertex, Agreement VM-EA-27-1093, Section 5. Billing and Payment, pages 1–2 (score 0.215): Vertex Mobile – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated invoic...
  [6] Harborline, Agreement HW-SMB-2027-0057, Section 9. General Terms, page 2 (score 0.211): Harborline Wireless – Section 9. General Terms 9. General Terms 9.1 Governing law. This Agreement is govern...
  [7] Vertex, Agreement VM-EA-27-1093, Section 9. General Terms, page 2 (score 0.201): Vertex Mobile – Section 9. General Terms 9. General Terms 9.1 Governing law. This Agreement is governed by ...
  [8] Nimbus, Agreement NW-BSA-2027-0418, Section 9. General Terms, page 2 (score 0.182): Nimbus Wireless – Section 9. General Terms 9. General Terms 9.1 Governing law. This Agreement is governed b...
```

With 8 chunks, all four General Terms sections are retrieved, and the answer compares the carriers side by side. The model formats it as a Markdown table.

#### 4. Searching one contract with `--carrier`

```bash
.venv/bin/python -m app.cli ask --carrier vertex "provide me details of dispute resolution"
```

```text
Searching only the Vertex contract.
The Vertex Mobile agreement is governed by **Washington state law**. Disputes are handled in the **state or federal courts in King County, Washington**. Either party may request mediation first, but the agreement does not say mediation is required. [2]

For **invoice disputes**, Acme must dispute the invoice **in writing within 60 days** and still pay any undisputed amounts on time. Payment is due within 30 days of the invoice date. [1]

The agreement’s general notice provision requires written notices to be sent to the addresses listed in the agreement or to an updated address a party has provided in writing. [2]

Sources:
  [1] Vertex, Agreement VM-EA-27-1093, Section 5. Billing and Payment, pages 1–2 (score 0.215): Vertex Mobile – Section 5. Billing and Payment 5. Billing and Payment 5.1 Invoices. One consolidated invoic...
  [2] Vertex, Agreement VM-EA-27-1093, Section 9. General Terms, page 2 (score 0.201): Vertex Mobile – Section 9. General Terms 9. General Terms 9.1 Governing law. This Agreement is governed by ...
  [3] Vertex, Agreement VM-EA-27-1093, Section 4. Service Levels and Support, page 1 (score 0.121): Vertex Mobile – Section 4. Service Levels and Support 4. Service Levels and Support 4.1 Network availabilit...
  [4] Vertex, Agreement VM-EA-27-1093, Section 3. Devices, page 1 (score 0.080): Vertex Mobile – Section 3. Devices 3. Devices 3.1 Device offer. Acme may buy devices on 36 monthly interest...
```

The filter limits the search to chunks whose `carrier` is `Vertex`, so all four slots come from that contract. The carrier name is case-insensitive; an unknown name lists the valid ones. The lower-scoring sources [3] and [4] aren't relevant, and the answer doesn't cite them.

### Chatbot

```bash
python -m streamlit run app/streamlit_app.py     # opens http://localhost:8502
```

- **Sidebar:** upload files and click "Add to knowledge base", or load the four contracts from `data/contracts`. See which files are stored and delete them. Pick the model (`gpt-6.2-sol` or the stronger `gpt-6.2-astra`) and how many chunks to retrieve. Optionally pick a carrier to search only that contract (default: All documents).
- **Chat:** answers cite the passages they used. Expand "Sources" to see file, page, chunk, score and text. The last 3 exchanges are sent along so follow-up questions make sense. Retrieval uses only the current question, so vague follow-ups ("tell me more") may find weaker passages.

Screenshots of the chatbot running against the four contracts, with the default settings (`gpt-6.2-sol`, 4 chunks). The model's wording can differ slightly from run to run.

**1. On start.** The sidebar lists the four contracts in the vector database (10 section chunks each) and the settings: model, chunks to retrieve, and the optional Carrier filter, set to "All documents".

![Chatbot on start, with the four contracts and settings in the sidebar](docs/images/01-start.png)

**2. Asking a question.** "when is the due date for payment" is answered from all four contracts, with numbered citations.

![Answer: payment is due within 30 days of the invoice date under all four agreements](docs/images/02-payment-answer.png)

**3. Checking the sources.** Expanding "Sources" shows each retrieved chunk: carrier, agreement number, section, pages, similarity score and the section text. All four are Section 5, Billing and Payment.

![Sources panel with the Billing and Payment section of each contract](docs/images/03-sources.png)

**4. Searching one contract.** With Carrier set to Vertex, a note above the chat confirms the filter, and "provide me details of dispute resolution" is answered only from the Vertex contract: Washington law, King County courts, optional mediation.

![Carrier filter set to Vertex, with the dispute resolution answer from the Vertex contract](docs/images/04-carrier-filter.png)

**5. A follow-up question.** After the Vertex answer, Carrier is set back to "All documents" and the follow-up "How does Nimbus handle dispute resolution compared to that?" is asked. The chatbot sends the last 3 exchanges along, noting that the earlier question searched only Vertex and which sources that answer cited. The answer contrasts Nimbus's binding arbitration in Dallas, Texas with the Vertex court process. Because only the current question is used for retrieval, this turn's passages are all Nimbus, and the model says so instead of re-checking the Vertex terms.

![Follow-up comparing Nimbus's arbitration with the earlier Vertex answer](docs/images/05-follow-up.png)

### Tests

```bash
python -m unittest discover -s tests/ingestion -t .
```

One test file per ingestion step, plus the chatbot, CLI and carrier filter. They use an in-memory fake vector database (`tests/fakes.py`) and a mock chat model, so they need no keys or network. They don't prove the real vector database calls work; for that, run `python -m app.cli ingest` and `python -m app.cli ask` with real keys.

---

## Part 2: Tools for invoice price checking

Checks every line of an invoice against the contract's agreed price and reports what was overbilled, underbilled, charged without a contract price, or needs a person to look at it. These are the building blocks the agent's tools will call; the agent loop that calls them comes in a later part.

```
invoice (PDF or JSON) ─► extract ─► match each line to a contract item ─► contract price on that date
                                                                                │
report (text or JSON) ◄─ explain ◄─ compare: Match / Mismatch / No contract match / Needs review
```

Money is handled as exact decimals throughout. The LLM only reads documents and picks matches; every status and every dollar figure is computed by code.

### Code

| File | What it does |
|---|---|
| `tools/extract.py` | Read an invoice or contract PDF into the models (OpenAI reads the text layer; numbers are taken exactly as printed) |
| `tools/models.py` | Contract, Invoice, line match, line result and report models (Pydantic, decimal money) |
| `tools/matching.py` | Invoice line → contract item, cheapest step first (see below) |
| `tools/units.py` | Unit names and conversions (box of 10 → each, lb → kg) |
| `tools/pricing.py` | The contract price on a date for a quantity: special rates, volume tiers, discounts |
| `tools/compare.py` | One line's status and reason codes, within the tolerance |
| `tools/explain.py` | Plain-English explanation of each line, built only from its numbers |
| `tools/report.py` | The whole invoice: totals, flags, text and JSON output |
| `tools/money.py` | Rounding and formatting |

### How matching works

Each line goes through these steps in order, and the first sure answer wins:

| Step | How | Confidence | Needs |
|---|---|---|---|
| 1. Exact SKU | the invoice SKU equals a contract SKU | 1.00 | nothing |
| 2. OCR-tolerant SKU | the SKU read with common scan mix-ups (O→0, I→1, S→5, B→8...) fits exactly one item | 0.95 | nothing |
| 3. Fuzzy description | text similarity at least 0.90 and clearly ahead of the runner-up | the score | nothing |
| 4. Vector search | the 5 closest items of this contract in the vector database | | vector database |
| 5. LLM judge | picks one of those 5 candidates, or none | its own | OpenAI |

A match below **0.85** confidence goes to review rather than being priced. The judge never sets a status or a price: it only names an item and a confidence. The vector database and the judge are only contacted when a line reaches step 4, so invoices whose lines all have SKUs need no API keys.

### Line statuses and totals

| Status | Meaning |
|---|---|
| **Match** | Price equals the contract price, or is within the tolerance ($0.01 per contract unit) |
| **Mismatch** | Price above the contract (overbilled) or below it (underbilled) |
| **No contract match** | No contract item for this line, so there's no agreed price to check |
| **Needs review** | Something makes the check unsafe: uncertain match, wrong vendor or currency, contract not active, unknown or missing unit, line total that doesn't add up, invalid quantity or price |

The summary adds up **overbilled**, **underbilled**, **held for review** and **not in contract**, and flags an invoice total that doesn't add up. Bill credits are checked when the contract lists them as a credit item: a credit smaller than agreed counts as overbilled.

### Run it

```bash
# Check an invoice. Lines without a SKU are matched by vector search + LLM, so sync the contract's items first:
python -m app.cli items sync data/examples/acme/acme_contract.json
python -m app.cli check data/examples/acme/acme_invoice.json --contract data/examples/acme/acme_contract.json

# Offline and repeatable: use hand-written matches instead of the matcher (no API keys)
python -m app.cli check data/examples/acme/acme_invoice.json --contract data/examples/acme/acme_contract.json \
    --matches data/examples/acme/acme_matches.json
python -m app.cli check ... --json           # the full report as JSON

# PDFs are read by OpenAI; extract saves what was read, to review it
python -m app.cli check data/examples/acme/acme_invoice.pdf --contract data/examples/acme/acme_contract.pdf
python -m app.cli extract data/examples/acme/acme_invoice.pdf --kind invoice -o invoice.json
```

### Example run

The 10-line Acme invoice from the design doc, with its hand-written matches (offline, so this output is exact):

```bash
python -m app.cli check data/examples/acme/acme_invoice.json --contract data/examples/acme/acme_contract.json \
    --matches data/examples/acme/acme_matches.json
```

```text
Invoice INV-2026-1210 from ACME Office Supply LLC, 2026-12-10, checked against contract C-2026-ACME

L1   Wireless Mouse                       Mismatch              +$40.00
     matched to Wireless Mouse (MOUSE-01) by sku, confidence 1.00
     The invoice charges $17.00 each, $2.00 (13.33%) more than the contract price of $15.00 each. Across 20 units that is $40.00 overbilled.

L2   65 Watt Laptop Power Adapter         Match                   $0.00
     matched to Laptop Charger 65W (CHG-65W) by llm, confidence 0.92
     The invoiced price of $29.00 each matches the contract price of $29.00 each.

L3   Premium cardstock sheet              Match                   $0.00
     matched to Premium cardstock, box of 10 sheets (CARD-BOX10) by sku, confidence 1.00
     The invoiced price of $1.00 each ($10.00 per box) matches the contract price of $10.00 per box.

L4   IT support, on site                  Mismatch             +$100.00
     matched to On-site IT support (SUP-HR) by sku, confidence 1.00
     The invoice charges $85.00 per hour, $10.00 (13.33%) more than the contract price of $75.00 per hour (special rate). Across 10 hours that is $100.00 overbilled.

L5   House blend ground coffee            Match                  -$0.03
     matched to Ground coffee, house blend (COF-KG) by sku, confidence 1.00
     The invoiced price of $2.04 per lb ($4.4974 per kg) is within tolerance of the contract price of $4.50 per kg: it differs by -$0.0026 per kg (-$0.03 in total), inside the $0.01 per kg tolerance.

L6   USB-C cable 1m                       Match                   $0.00
     matched to USB-C cable, 1 m (USBC-1M) by sku, confidence 1.00
     The invoiced price of $6.50 each matches the contract price of $6.50 each (volume tier).

L7   Toner cartridge X5                   Match                   $0.00
     matched to Toner cartridge X5 (TONER-X5) by sku, confidence 1.00
     The invoiced price of $72.00 each matches the contract price of $72.00 each (after the negotiated discount).

L8   LED desk lamp                        No contract match         n/a
     No contract item matches this line, so there is no agreed price to check it against.

L9   Laptop charger                       Needs review              n/a
     matched to Laptop Charger 65W (CHG-65W) by llm, confidence 0.55
     Held for review because the match to the contract item Laptop Charger 65W is uncertain (confidence 0.55, below 0.85). On the data as read, the invoiced $35.00 each would be $6.00 above the contract price of $29.00 each.

L10  Keyboard wrist rest                  Needs review              n/a
     matched to Keyboard wrist rest (WRIST-01) by ocr_sku, confidence 0.95
     Held for review because quantity times unit price ($150.00) does not equal the line total ($105.00), which suggests a data-extraction error. On the data as read, the invoiced $15.00 each would match the contract price of $15.00 each.

Summary: 5 Match, 2 Mismatch, 1 No contract match, 2 Needs review
Overbilled $140.00 · underbilled $0.00 · held for review $175.00 · not in contract $90.00
```

The units are converted before comparing (L3 per sheet vs per box, L5 per lb vs per kg), the special support rate and the volume tier are applied (L4, L6), and the two uncertain lines are held for review with what they would cost if the data is right (L9, L10).

### Sample invoices

`data/invoices/` has 18 fictional invoices, each aimed at one kind of leak or data problem: 7 against the Acme office-supply contract and 11 monthly phone bills against the four carrier agreements (price lists in `data/contracts/`). Every line's expected result is worked out by hand in `expected.json`. [data/invoices/README.md](data/invoices/README.md) lists what each one tests and what it should find.

```bash
python -m app.cli check data/invoices/nimbus_2027_06_leaks.json --contract data/contracts/nimbus.json \
    --matches data/invoices/nimbus_2027_06_leaks.matches.json
```

### Tests

```bash
python -m unittest discover -s tests/tools -t .
```

Pricing, units, comparison, matching (with a fake vector database and a fake judge), extraction (with a mock model), the report, and all 18 sample invoices against their expected results. No keys or network needed.

---

## Adding a new part

Each weekly part follows the same pattern:

1. **Code:** a folder for the new layer, next to `ingestion/` and `tools/`. If it can be run, add its commands to `app/cli.py`.
2. **Tests:** a matching folder under `tests/`, runnable on its own with `python -m unittest discover -s tests/<folder> -t .`.
3. **README:** a row in the [Parts table](#fin_leakage_find_agent), and a `## Part N: …` section with the same headings: what it does, code, how it works, run it, example run, tests.

## Running all tests

```bash
python -m unittest -v
```

Runs every part's tests from this folder. `../run_tests.sh` in the repo root runs these together with the other apps' tests.

`pip install -r requirements.txt` also installs a `fin-leakage` command that does the same as `python -m app.cli`. It doesn't work while this folder is in iCloud Drive (as under `~/Documents`): iCloud hides `.venv`, and Python then skips the editable install. `python -m app.cli` works either way.
