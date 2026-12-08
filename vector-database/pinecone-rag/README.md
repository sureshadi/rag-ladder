# Pinecone RAG + document chatbot

Upload `.txt`, `.md` or PDF files, store their chunks in Pinecone, and ask questions about them, either in a local browser chatbot or from the command line.

```
file ─► split ─► Pinecone index "rag-docs" (Pinecone embeds the text: llama-text-embed-v2)
          ├─ contract PDFs (numbered sections): one chunk per section
          └─ everything else: 500-character chunks
question ─► Pinecone search (top k chunks) ─► OpenAI gpt-6.2-sol answers from them, citing [1], [2]...
```

## Setup

```bash
cd vector-database/pinecone-rag
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # add OPENAI_API_KEY and PINECONE_API_KEY
```

A Pinecone API key comes from https://app.pinecone.io. The index `rag-docs` is created automatically on first use (serverless, aws us-east-1). Set `PINECONE_INDEX` in `.env` to use another name.

## Chatbot

```bash
streamlit run chatbot.py     # opens http://localhost:8501
```

- **Sidebar:** upload files and click "Add to knowledge base", or load the sample docs from `../docs`. See which files are stored and delete them. Pick the model (`gpt-6.2-sol` or the stronger `gpt-6.2-astra`) and how many chunks to retrieve. Optionally pick a carrier to search only that contract (default: All documents).
- **Chat:** answers cite the passages they used. Expand "Sources" to see file, page, chunk, score and text. The last 3 exchanges are sent along so follow-up questions make sense. Retrieval uses only the current question, so vague follow-ups ("tell me more") may find weaker passages.

## Command line

```bash
python cli.py ingest                     # upload ../docs
python cli.py ingest notes.md report.pdf # upload specific files or folders
python cli.py ask "What did the President say about jobs?"
python cli.py ask                        # interactive mode
python cli.py ask --carrier nimbus "What is the early termination fee?"   # one carrier only
python cli.py verify                     # would ingest change any chunks? (uploads nothing)
python cli.py list                       # files stored in Pinecone
python cli.py delete notes.md            # remove a file
```

**Verify:** `cli.py verify [files or folders]` (default `../docs`) chunks each file locally and compares the chunk IDs with what Pinecone stores. Each file is reported as `OK`, `DIFFERS` (with the IDs an ingest would add or remove), `NOT STORED` or `ERROR`. It exits with code 1 if anything differs, needs only `PINECONE_API_KEY`, and never writes to Pinecone or calls an embedding model.

**Carrier filter:** `--carrier` (CLI) or the Carrier dropdown (chatbot) restricts the search to chunks whose `carrier` matches, using a Pinecone metadata filter. Case is ignored in the CLI; an unknown name lists the valid carriers. Non-contract documents are excluded while a carrier is selected.

## How storage works

| Setting | Value |
|---|---|
| Chunking (contracts) | PDFs with numbered sections (`1. Term and Renewal`, ...): one chunk per top-level section, see `contract_chunker.py` |
| Chunking (other files) | `RecursiveCharacterTextSplitter`, 500 chars, 50 overlap, separators `["\n", ". ", " ", ""]` |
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

Tests use an in-memory fake Pinecone index (`fakes.py`) and a mock chat model, so they need no keys or network. They don't prove the real Pinecone calls work; for that, run `cli.py ingest` and `cli.py ask` with real keys.
