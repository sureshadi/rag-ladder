# rag-ladder

From embeddings to a document chatbot, one rung at a time. Three small Python apps that build up from embeddings to retrieval-augmented generation (RAG). Each app turns text into vectors, stores them, and answers questions from the closest matches.

| App | What it does | Vector store | Interface |
|---|---|---|---|
| [embeddings-app](vector-database/embeddings-app/) | Converts text into an OpenAI embedding and shows the vector with summary stats | none | Command line |
| [rag-app](vector-database/rag-app/) | Answers questions about the `.txt` files in `docs/` with LangChain, citing the passages it used | FAISS, a local index file | Command line |
| [Fin_leakage_find_Agent](Fin_leakage_find_Agent/) | Invoice price-leakage agent, built in weekly parts. Part 1: RAG over contracts in a vector database, with a chatbot; contract PDFs are chunked one section at a time, and a carrier filter can narrow the search to one contract. Part 2: tools that match each invoice line to a contract item and check its price | Pinecone, a cloud index | Command line and Streamlit chatbot |

All three use OpenAI's models. Embeddings come from `text-embedding-3-small` in the first two apps; Fin_leakage_find_Agent uses Pinecone's built-in `llama-text-embed-v2` instead. Answers come from `gpt-6.2-sol` by default.

## Repository layout

```
vector-database/
├── docs/                    Sample documents: the 2010 State of the Union address (.txt)
│                            and four fictional carrier agreements with Acme (.pdf)
├── embeddings-app/
│   ├── embed.py             The whole app
│   └── tests/
└── rag-app/
    ├── rag.py               The whole app
    └── tests/
Fin_leakage_find_Agent/      Invoice price-leakage agent: Part 1 RAG over contracts, Part 2 invoice-checking tools
├── ingestion/               Part 1: read, clean, chunk and ingest contracts into Pinecone; cited answers; config
├── tools/                   Part 2: invoice price checking (extract, match, price, compare, report)
├── app/                     Command line (python -m app.cli) and Streamlit chatbot
├── tests/                   ingestion/ and tools/ unit tests, with an in-memory fake Pinecone index
├── data/                    Example and sample invoices and contracts, with expected results
├── docs/                    Design doc and README screenshots
└── pyproject.toml           Package definition and dependencies
SQLite/                      Loads travel-insurance claims data from JSON into a local SQLite database
├── load_claims.py, schema.sql
├── claims_sql.py            Plain-English questions -> read-only SQL (text-to-SQL)
├── config.py                Chatbot settings read from SQLite/.env
├── chatbot/app.py           Streamlit chatbot for the claims database
└── tests/
run_tests.sh                 Runs every app's tests and prints a summary
.agents/skills/              Agent skills used while building the apps (see below)
```

Every app keeps its unit tests in a `tests/` folder. embeddings-app and rag-app are each a single script; SQLite has a loader script plus a small chatbot. Fin_leakage_find_Agent is larger, so its code is split into three packages: `ingestion` (with the settings in `config.py`), `tools`, and `app` (the command line and the chatbot). `pip install -r requirements.txt` installs that code in editable mode, alongside its dependencies. Run its commands from the `Fin_leakage_find_Agent` folder as `python -m app.cli ...`, and start the chatbot with `python -m streamlit run app/streamlit_app.py`. Its [Project layout](Fin_leakage_find_Agent/README.md#project-layout) section has the details.

## Getting started

You need Python 3.10 or later and an [OpenAI API key](https://platform.openai.com/api-keys). Fin_leakage_find_Agent also needs a [Pinecone API key](https://app.pinecone.io).

Each app is self-contained, with its own dependencies and keys. To set one up:

```bash
cd vector-database/rag-app          # or vector-database/embeddings-app, Fin_leakage_find_Agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                # then add your API keys to .env
```

Then follow that app's README:

- **embeddings-app:** `python embed.py "The quick brown fox"`
- **rag-app:** `python rag.py "What did the President say about jobs?"`
- **Fin_leakage_find_Agent:** `python -m app.cli ingest`, then `python -m app.cli ask --carrier nimbus "What is the early termination fee?"` or `python -m streamlit run app/streamlit_app.py`. `python -m app.cli verify` checks whether an ingest would change anything, without uploading. For Part 2, `python -m app.cli check` checks an invoice against its contract. See [Example runs](Fin_leakage_find_Agent/README.md#example-runs) for real questions and their output.

Keep keys in `.env`, which git ignores. Never put real keys in `.env.example`, because that file is committed.

## Configuration (Fin_leakage_find_Agent)

Besides the API keys, Fin_leakage_find_Agent reads these settings from its `.env`, so they can change without touching the code. All are optional and default to the values below. `ingestion/config.py` reads and checks them, and `.env.example` lists them commented out.

| Group | Setting | Default |
|---|---|---|
| Models | `OPENAI_MODELS` (offered in the chatbot and `--model`) | `gpt-6.2-sol,gpt-6.2-astra` |
| | `OPENAI_MODEL` (default; must be in the list) | `gpt-6.2-sol` |
| Retrieval | `RAG_TOP_K` (chunks per question, 1–10) | `4` |
| | `RAG_HISTORY_TURNS` (earlier exchanges sent with a follow-up, `0` = none) | `3` |
| Chunking | `CHUNK_SIZE` (characters, non-contract files) | `500` |
| | `CHUNK_OVERLAP` (must be smaller than `CHUNK_SIZE`) | `50` |
| Pinecone | `PINECONE_INDEX` | `rag-docs` |
| | `PINECONE_NAMESPACE` | `__default__` |
| Docs folder | `DOCS_DIR` (default for `ingest`, `verify` and "Load sample docs") | `../vector-database/docs` |

- **Re-ingest after changing chunking.** The new sizes apply only to files uploaded afterwards; `python -m app.cli verify` shows which stored files differ. Contracts are always one chunk per section.
- **The command line and chatbot still override.** `--k`, `--model` and the sidebar controls beat the `.env` defaults, and a variable set in the shell beats `.env`.
- **Bad values stop the app** with a plain message, such as `Bad setting in .env: CHUNK_SIZE must be a whole number, got 'big'`.
- **The tests always use the defaults**, whatever `.env` says.

embeddings-app and rag-app keep their settings in the code. See Fin_leakage_find_Agent's [Configuration](Fin_leakage_find_Agent/README.md#configuration) section for details.

## How the RAG apps work

1. **Chunk.** Documents are split into chunks, using one of two strategies:
   - **Fixed-size chunks** (both apps): at most 500 characters, with 50 characters of overlap (`CHUNK_SIZE` / `CHUNK_OVERLAP` in Fin_leakage_find_Agent). The splitter (LangChain's `RecursiveCharacterTextSplitter`) tries line breaks first, then sentence ends, then spaces.
   - **Section chunks** (Fin_leakage_find_Agent, contract PDFs): one chunk per top-level section, described below.
2. **Embed and store.** Each chunk becomes a vector and goes into FAISS or Pinecone.
3. **Retrieve.** A question is embedded the same way, and the closest chunks are found (4 by default; `RAG_TOP_K` in Fin_leakage_find_Agent). In Fin_leakage_find_Agent, an optional carrier filter limits the search to one contract.
4. **Generate.** The chunks and the question go to the OpenAI model. It is told to answer only from those chunks, cite them like `[1]`, and say so when the answer isn't there.

**Follow-up questions (Fin_leakage_find_Agent).** The chatbot and the interactive `python -m app.cli ask` mode send the last 3 exchanges (`RAG_HISTORY_TURNS`) along with each question, so a follow-up such as "How does Nimbus handle dispute resolution compared to that?" makes sense. Each earlier exchange carries two extra details:

- **The carrier filter**, if one was used. The question is marked like `[Searched only the Vertex contract] provide me details of dispute resolution`.
- **The sources the earlier answer cited**, listed under it.

Without these, the model couldn't tell which contract an earlier answer covered. It also read the earlier answer's `[2]` as the new passage `[2]`. In testing, that made it claim its correct Vertex answer had "misstated Nimbus's dispute terms". The prompt now also says that citation numbers in earlier answers refer to that answer's own sources.

Retrieval still uses only the current question. A follow-up as vague as "what about Nimbus?" can therefore fetch the wrong section, so name the topic in a follow-up. [Chatbot example 5](Fin_leakage_find_Agent/README.md#chatbot-example-runs) shows a follow-up working.

## Contract chunking (Fin_leakage_find_Agent)

Contracts are written in numbered sections, and a question is usually about one of them, such as "What is the early termination fee?". Cutting a contract every 500 characters would separate a clause from its section header and mix neighbouring sections. Fin_leakage_find_Agent therefore gives each section its own chunk. It uses this for any PDF with at least three numbered headers in sequence (`1.`, `2.`, `3.`, …), and fixed-size chunks for everything else.

The rules, in [chunk_contracts.py](Fin_leakage_find_Agent/ingestion/chunk_contracts.py):

1. **Split only at top-level headers:** a number, a full stop, a space, then a capitalised title, such as `6. Early Termination`. Sub-clauses such as `6.1` stay inside their section, along with any table in it. A header must be the next number in sequence, so a wrapped line that happens to start with "5. " isn't mistaken for one.
2. **Read the whole document first.** A section that crosses a page break stays one chunk, and the chunk records the pages it starts and ends on.
3. **Remove page boilerplate before splitting.** The disclaimer and page-number line at the top of each page would otherwise land in the middle of sections.
4. **Keep the opening paragraph as section 0 "Parties".** It names the carrier, the agreement number and the effective date. The Signatures section is skipped.
5. **Start each chunk with a context line,** such as `Nimbus Wireless – Section 6. Early Termination`. On its own, a section says "Acme may…" but not which carrier's contract it belongs to.

Tables are extracted in layout mode, so the pricing table reads as rows like `Price per line: $45.00 per month` instead of running together.

Every section chunk stores this metadata, under a deterministic ID built from the carrier and section number, such as `nimbus-s06`:

| Field | Example | Used for |
|---|---|---|
| `carrier` | `Nimbus` | The carrier filter |
| `agreement_no` | `NW-BSA-2027-0418` | Citations |
| `effective_date` | `2027-01-01` | Questions about which contract applies when |
| `file` | `Nimbus_Wireless_Acme_Agreement.pdf` | Citations, finding the source |
| `section_number`, `section_title` | `6`, `Early Termination` | Citations |
| `page_start`, `page_end` | `2`, `2` | Citations |
| `text` | the full section text | Showing what was found |

Citations then read like *Vertex, Agreement VM-EA-27-1093, Section 5. Billing and Payment, pages 1–2*.

**Carrier filter:** `python -m app.cli ask --carrier nimbus "…"`, or the Carrier dropdown in the chatbot, searches only that carrier's contract. It's applied as a Pinecone metadata filter on `carrier`. Documents without a carrier, such as the speech, are left out while a carrier is selected.

## Checking what an ingest would change

Chunk IDs are deterministic (`nimbus-s06`, `sotu_address_obama.txt#42`), so re-ingesting an unchanged file overwrites the same chunks and the chunk count stays the same. To confirm this without uploading anything, run:

```bash
cd Fin_leakage_find_Agent
.venv/bin/python -m app.cli verify                 # every file in ../vector-database/docs
.venv/bin/python -m app.cli verify notes.md a.pdf  # specific files or folders
```

`verify` chunks each file locally and compares the chunk IDs with what Pinecone stores, which is stricter than comparing counts. It reports each file as:

| Status | Meaning |
|---|---|
| `OK` | Pinecone already has exactly these chunks; an ingest would change nothing |
| `DIFFERS` | Lists the chunk IDs an ingest would add or remove |
| `NOT STORED` | The file isn't in Pinecone yet |
| `ERROR` | The file couldn't be read or chunked |

It exits with code 1 if any file differs, so it can serve as a pass/fail check. It needs only the Pinecone API key, and it never writes to Pinecone or calls an embedding model.

## Claims database (SQLite)

[SQLite/](SQLite/) turns travel-insurance claims data from JSON files into a local SQLite database, `claims.db`, so it can be queried with SQL. The loader uses only Python's standard library (`sqlite3`, `json`), so it needs nothing installed.

The JSON files go in `SQLite/data/`, one file per table. Neither the data nor the database is committed, because claims data contains personal information. `SQLite/.gitignore` keeps `data/`, `*.db`, `*.csv`, `*.xlsx` and similar files out of git.

```bash
cd SQLite
python3 load_claims.py                       # build or rebuild claims.db from data/*.json
open -a "DB Browser for SQLite" claims.db    # browse it (macOS: brew install --cask db-browser-for-sqlite)
```

[schema.sql](SQLite/schema.sql) defines seven tables. Lists inside a record, such as a policy's exclusions or a claim's documents, become rows in their own table:

| Table | Key | Links to | From |
|---|---|---|---|
| `customers` | `customer_id` | `policies` | `customers.json` |
| `policies` | `policy_id` | `customers` | `policies.json` |
| `policy_exclusions` | `policy_id`, `exclusion` | `policies` | the `exclusions` list in `policies.json` |
| `claim_history` | `history_id` | `customers` | `claim_history.json` |
| `test_claims` | `claim_id` | `customers`, `policies` | `test_claims.json` |
| `claim_documents` | `claim_id`, `document` | `test_claims` | the `documents` list in `test_claims.json` |
| `expected_decisions` | `claim_id` | `test_claims` | `expected_decisions.json` |

Dates are stored as ISO text (`2026-08-01`), which SQLite's date functions understand, and amounts as whole US dollars. Category values such as `APPROVED` or `ESCALATE` are stored exactly as they appear in the files.

Each run rebuilds the database from scratch. Foreign keys are enforced, so a record that points to a missing customer or policy stops the load with an error, and a record missing a field is reported by file and record number. The load runs in a temporary file, so a failed run leaves the previous `claims.db` unchanged.

For example, to see each test claim's expected decision and its documents:

```sql
SELECT t.claim_id, t.transport_mode, t.amount_usd, e.expected_decision,
       group_concat(d.document, ', ') AS documents
FROM test_claims t
JOIN expected_decisions e USING (claim_id)
JOIN claim_documents d USING (claim_id)
GROUP BY t.claim_id;
```

[SQLite/README.md](SQLite/README.md) shows how to run queries (terminal, DB Browser or Python), how to check a load, and more example queries.

**Plain-English questions.** A Streamlit chatbot (`python -m streamlit run chatbot/app.py` from `SQLite/`, after `pip install -r requirements.txt` and adding `OPENAI_API_KEY` to `SQLite/.env`) turns a question such as "Which test claims are over $1,000?" into SQL and answers with text, a table and the SQL it ran. It opens the database read-only, and an SQLite authorizer refuses anything but reading. Customer names, emails, phone numbers and birth dates are hidden, so they never reach OpenAI. See [Ask in plain English](SQLite/README.md#ask-in-plain-english-chatbot). Its models, follow-up history, row limits, query time limit and database file can be set in `SQLite/.env` ([Configuration](SQLite/README.md#configuration)); the hidden columns and read-only rules stay in code.

## Tests

Each app has unit tests in its `tests/` folder. They need no API keys or network: they use fake embeddings, fake models and, for Fin_leakage_find_Agent, an in-memory stand-in for Pinecone (`tests/fakes.py`).

To run every app's tests at once, from the repository root (each app's `.venv` must be set up first, as in Getting started):

```bash
./run_tests.sh
```

It runs each app with its own virtual environment, prints one line per app, and exits with code 1 if any app fails or has no `.venv`. To run one app's tests:

```bash
cd <app folder>                     # e.g. vector-database/rag-app, SQLite or Fin_leakage_find_Agent
.venv/bin/python -m unittest -v
```

The SQLite loader's tests use small made-up records, never the real claims data, and need no virtual environment:

```bash
cd SQLite
python3 -m unittest -v
```

## Agent skills

`.agents/skills/` holds third-party agent skills used during development, installed with `npx skills add`. `skills-lock.json` records their sources. They aren't needed to run the apps.

| Skills | Source |
|---|---|
| `gemini-api-dev` | [google-gemini/gemini-skills](https://github.com/google-gemini/gemini-skills) |
| `openai-docs` | [openai/skills](https://github.com/openai/skills) |
| `langchain-build-agent` | [langchain-ai/langchain-skills](https://github.com/langchain-ai/langchain-skills) |
| `pinecone-*` (9 skills) | [pinecone-io/skills](https://github.com/pinecone-io/skills) |

Each skill stays under its original license.
