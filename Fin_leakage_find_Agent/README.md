# Fin_leakage_find_Agent: Pinecone RAG + document chatbot

Upload `.txt`, `.md` or PDF files, store their chunks in Pinecone, and ask questions about them, either in a local browser chatbot or from the command line.

```
file ─► split ─► Pinecone index "rag-docs" (Pinecone embeds the text: llama-text-embed-v2)
          ├─ contract PDFs (numbered sections): one chunk per section
          └─ everything else: 500-character chunks
question ─► Pinecone search (top k chunks) ─► OpenAI gpt-6.2-sol answers from them, citing [1], [2]...
```

## Setup

```bash
cd Fin_leakage_find_Agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # installs this folder's code (editable) and its dependencies
cp .env.example .env     # add OPENAI_API_KEY and PINECONE_API_KEY
```

A Pinecone API key comes from https://app.pinecone.io. The index `rag-docs` is created automatically on first use (serverless, aws us-east-1).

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
| `PINECONE_INDEX` | `rag-docs` | Index name; a new name creates a new, empty index |
| `PINECONE_NAMESPACE` | `__default__` | Namespace inside the index, to keep separate sets of documents |
| `INVOICE_ITEMS_NAMESPACE` | `contract-items` | Namespace for contract line items used to match invoice lines; must differ from `PINECONE_NAMESPACE` |
| `DOCS_DIR` | `../vector-database/docs` | Default folder for `ingest`, `verify` and "Load sample docs"; relative to this folder |

- **Re-ingest after changing chunking.** `CHUNK_SIZE` and `CHUNK_OVERLAP` only affect files uploaded afterwards; `verify` shows which stored files differ. Contracts are always one chunk per section.
- **Shell variables win.** A variable already set in the shell overrides `.env`.
- **Bad values stop the app.** For example `CHUNK_SIZE=big` prints `Bad setting in .env: CHUNK_SIZE must be a whole number, got 'big'`.
- **The tests ignore `.env` settings.** They always use the defaults.

## Project layout

```
Fin_leakage_find_Agent/
├── ingestion/                  Part 1: contract files -> searchable chunks in Pinecone
│   ├── config.py               Settings read from .env, with defaults and checks
│   ├── read_contracts.py       1. Read: find files, get text out of .txt, .md and .pdf
│   ├── clean_contracts.py      2. Clean: drop page boilerplate and blank lines, tidy tables
│   ├── chunk_contracts.py      3. Chunk: one chunk per numbered contract section, else 500-character chunks
│   ├── ingest_contracts.py     4. Ingest: upload a file's chunks, verify against Pinecone, remove
│   ├── vector_store.py         The Pinecone index: connect, upsert, delete, list, search
│   ├── sync_contract_items.py  Contract items in their own namespace, for matching invoice lines
│   └── ask_contracts.py        Retrieve, then generate an answer with OpenAI, citing the passages
├── tools/                      Part 2: invoice price checking, what the agent's tools will call
│   ├── extract.py              Read an invoice or contract PDF (OpenAI)
│   ├── models.py               Contract, Invoice, line and report models
│   ├── matching.py             Invoice line -> contract item (SKU, fuzzy, Pinecone + LLM judge)
│   ├── units.py, pricing.py    Unit conversion; the contract price on a date for a quantity
│   ├── compare.py              One line's status: Match, Mismatch, No contract match, Needs review
│   ├── explain.py              Plain-English explanations
│   ├── report.py               Totals, flags, text and JSON output
│   └── money.py                Rounding and formatting
├── app/                        How to run it
│   ├── cli.py                  The command line (all commands): python -m app.cli --help
│   └── streamlit_app.py        Streamlit chatbot
├── tests/
│   ├── ingestion/              One test file per ingestion module (and config), plus chatbot, CLI and carrier-filter tests
│   ├── tools/                  Invoice checking tests (helpers.py builds contracts, lines, matches)
│   └── fakes.py                In-memory fake Pinecone index, and a tiny PDF builder
├── data/
│   ├── examples/acme/          The 10-line example invoice and contract from the design doc
│   ├── contracts/              Carrier price lists (Harborline, Nimbus, Quillon, Vertex)
│   └── invoices/               18 sample invoices with expected results (see its README)
├── scripts/make_sample_pdfs.py Builds the sample PDFs from their JSON
├── docs/
│   ├── design.md               Design and implementation
│   └── images/                 Screenshots used in this README
├── pyproject.toml              Package definition, dependencies and the fin-leakage command
└── requirements.txt            "-e .": installs this folder's code in editable mode
```

`pip install -r requirements.txt` installs `ingestion`, `tools` and `app` in editable mode, with a `fin-leakage` command that does the same as `python -m app.cli`. Run every command from this folder: the command line (`python -m app.cli`), the chatbot (started with `python -m streamlit`) and the tests then find the code directly, even if the editable install isn't active. That matters when this folder is in iCloud Drive (as under `~/Documents`): iCloud hides `.venv`, Python then skips the editable install, and the `fin-leakage` command can't find the code. `python -m app.cli` works either way.

## Example runs

These are real runs against the four contracts in `../vector-database/docs`, after `ingest`. Run them from this folder. The model's wording can differ slightly from run to run; the retrieved sources and scores stay the same. Each source line is shortened by the CLI.

### 1. A question every contract answers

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

### 2. When the default 4 chunks aren't enough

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

### 3. Retrieving more chunks with `--k`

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

### 4. Searching one contract with `--carrier`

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

## Chatbot

```bash
python -m streamlit run app/streamlit_app.py     # opens http://localhost:8502
```

- **Sidebar:** upload files and click "Add to knowledge base", or load the sample docs from `../vector-database/docs`. See which files are stored and delete them. Pick the model (`gpt-6.2-sol` or the stronger `gpt-6.2-astra`) and how many chunks to retrieve. Optionally pick a carrier to search only that contract (default: All documents).
- **Chat:** answers cite the passages they used. Expand "Sources" to see file, page, chunk, score and text. The last 3 exchanges are sent along so follow-up questions make sense. Retrieval uses only the current question, so vague follow-ups ("tell me more") may find weaker passages.

### Chatbot example runs

Screenshots of the chatbot running against the four contracts, with the default settings (`gpt-6.2-sol`, 4 chunks). The model's wording can differ slightly from run to run.

**1. On start.** The sidebar lists the four contracts in Pinecone (10 section chunks each) and the settings: model, chunks to retrieve, and the optional Carrier filter, set to "All documents".

![Chatbot on start, with the four contracts and settings in the sidebar](docs/images/01-start.png)

**2. Asking a question.** "when is the due date for payment" is answered from all four contracts, with numbered citations.

![Answer: payment is due within 30 days of the invoice date under all four agreements](docs/images/02-payment-answer.png)

**3. Checking the sources.** Expanding "Sources" shows each retrieved chunk: carrier, agreement number, section, pages, similarity score and the section text. All four are Section 5, Billing and Payment.

![Sources panel with the Billing and Payment section of each contract](docs/images/03-sources.png)

**4. Searching one contract.** With Carrier set to Vertex, a note above the chat confirms the filter, and "provide me details of dispute resolution" is answered only from the Vertex contract: Washington law, King County courts, optional mediation.

![Carrier filter set to Vertex, with the dispute resolution answer from the Vertex contract](docs/images/04-carrier-filter.png)

**5. A follow-up question.** After the Vertex answer, Carrier is set back to "All documents" and the follow-up "How does Nimbus handle dispute resolution compared to that?" is asked. The chatbot sends the last 3 exchanges along, noting that the earlier question searched only Vertex and which sources that answer cited. The answer contrasts Nimbus's binding arbitration in Dallas, Texas with the Vertex court process. Because only the current question is used for retrieval, this turn's passages are all Nimbus, and the model says so instead of re-checking the Vertex terms.

![Follow-up comparing Nimbus's arbitration with the earlier Vertex answer](docs/images/05-follow-up.png)

## Command line

```bash
python -m app.cli ingest                     # upload ../vector-database/docs
python -m app.cli ingest notes.md report.pdf # upload specific files or folders
python -m app.cli ask "What did the President say about jobs?"
python -m app.cli ask                        # interactive mode
python -m app.cli ask --carrier nimbus "What is the early termination fee?"   # one carrier only
python -m app.cli verify                     # would ingest change any chunks? (uploads nothing)
python -m app.cli list                       # files stored in Pinecone
python -m app.cli delete notes.md            # remove a file
```

**Verify:** `python -m app.cli verify [files or folders]` (default `../vector-database/docs`) chunks each file locally and compares the chunk IDs with what Pinecone stores. Each file is reported as `OK`, `DIFFERS` (with the IDs an ingest would add or remove), `NOT STORED` or `ERROR`. It exits with code 1 if anything differs, needs only `PINECONE_API_KEY`, and never writes to Pinecone or calls an embedding model.

**Carrier filter:** `--carrier` (CLI) or the Carrier dropdown (chatbot) restricts the search to chunks whose `carrier` matches, using a Pinecone metadata filter. Case is ignored in the CLI; an unknown name lists the valid carriers. Non-contract documents are excluded while a carrier is selected.

## How storage works

| Setting | Value |
|---|---|
| Chunking (contracts) | PDFs with numbered sections (`1. Term and Renewal`, ...): one chunk per top-level section, see `ingestion/chunk_contracts.py` |
| Chunking (other files) | `RecursiveCharacterTextSplitter`, 500 chars, 50 overlap (`CHUNK_SIZE`, `CHUNK_OVERLAP`), separators `["\n", ". ", " ", ""]` |
| Index | Pinecone document index; field `chunk_text` with built-in embedding + full-text search |
| Contract record | `_id` = `<carrier>-s<NN>` (e.g. `nimbus-s06`); `chunk_text` (context line + section), `carrier`, `agreement_no`, `effective_date` (ISO), `file`, `section_number`, `section_title`, `page_start`, `page_end`, `text` |
| Other record | `_id` = `<file>#<n>`; `chunk_text`, `file`, `chunk`, and `page` for PDFs |
| Upload | batches of up to 96 chunks (Pinecone's limit when it embeds the text) |

Contract chunks start with a context line such as `Nimbus Wireless – Section 6. Early Termination` so search knows which carrier a section belongs to. The page boilerplate is removed before splitting, sections crossing a page break stay whole, and Section 10 "Signatures" is skipped.

- **Re-uploading a file with the same name replaces it.** Matching chunk IDs are overwritten, and chunks the new version no longer has are deleted.
- **Pinecone indexes uploads asynchronously.** The app waits until the newest chunk is searchable.
- **Deletes also take a few seconds to show up.**
- **File names must be unique.** Two different files with the same name replace each other.

## Tests

```bash
python -m unittest -v
```

The tests are in `tests/`; run them from this folder. They use an in-memory fake Pinecone index (`tests/fakes.py`) and a mock chat model, so they need no keys or network. They don't prove the real Pinecone calls work; for that, run `python -m app.cli ingest` and `python -m app.cli ask` with real keys.
