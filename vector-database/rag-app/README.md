# RAG app (LangChain + FAISS + OpenAI)

Ask questions about the `.txt` files in `../docs` (currently a fictional accounts-payable invoice review policy, `ap_invoice_review_policy.txt`).

```
docs/*.txt ─► split (500 chars) ─► embed (text-embedding-3-small) ─► FAISS index (faiss_index/)
question ─► embed ─► FAISS top-k chunks ─► gpt-6.2-sol answers from those chunks, citing [1], [2]...
```

## Setup

```bash
cd vector-database/rag-app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your OpenAI API key in .env
```

## Usage

```bash
python rag.py "When must overbilled amounts be disputed?"
python rag.py                              # interactive mode; empty line quits
python rag.py "..." --k 6                  # retrieve 6 chunks (default 4)
python rag.py "..." --model gpt-6.2-astra  # stronger, more expensive model
python rag.py --rebuild                    # force a fresh index
python rag.py --chunks                     # show the chunks (no API key needed)
```

Each answer is followed by its sources: file, chunk number, FAISS distance (lower = closer) and a snippet.

The first run embeds all chunks and saves the index to `faiss_index/`. Later runs load it from disk. It is rebuilt automatically if a file in `docs/` changes or the chunking or embedding settings change.

## Chunking

| Setting | Value |
|---|---|
| Splitter | `RecursiveCharacterTextSplitter` |
| `chunk_size` | 500 characters |
| `chunk_overlap` | 50 characters |
| `separators` | `["\n", ". ", " ", ""]` |

The document has one paragraph per line, so `\n` is tried first and short paragraphs stay whole. Paragraphs longer than 500 characters (up to 622 in this file) fall back to sentence breaks, then spaces, so no chunk goes over 500. On the current document this gives 12 chunks of 124–497 characters (average 326).

## Notes

- **`langchain-community`** provides the FAISS and TextLoader classes. LangChain has announced it is being retired, but it is still the official home of the FAISS integration. The app hides its import-time notice.
- **`allow_dangerous_deserialization=True`** is needed to load a saved FAISS index, because the index is stored with Python's pickle format. That is safe here only because the app loads an index it built itself; never point it at an index from somewhere else.
- **Models:** `text-embedding-3-small` for embeddings; `gpt-6.2-sol` (OpenAI's lower-cost GPT-6.2) for answers. The GPT-6.2 models don't accept `temperature`, so it isn't set.

## Tests

The tests are in `tests/`; run them from this folder. They use fake embeddings and a fake chat model, so they need no API key or network. The chunking tests run on the real document.

```bash
python -m unittest -v
```
