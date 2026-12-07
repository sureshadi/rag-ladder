# rag-ladder

From embeddings to a document chatbot, one rung at a time. Three small Python apps that build up from embeddings to retrieval-augmented generation (RAG). Each app turns text into vectors, stores them, and answers questions from the closest matches.

| App | What it does | Vector store | Interface |
|---|---|---|---|
| [embeddings-app](vector-database/embeddings-app/) | Converts text into an OpenAI embedding and shows the vector with summary stats | none | Command line |
| [rag-app](vector-database/rag-app/) | Answers questions about `docs/` with LangChain, citing the passages it used | FAISS, a local index file | Command line |
| [pinecone-rag](vector-database/pinecone-rag/) | The same RAG pipeline on Pinecone, plus a chatbot for uploading `.txt`, `.md` and PDF files | Pinecone, a cloud index | Command line and Streamlit chatbot |

All three use OpenAI's models. Embeddings come from `text-embedding-3-small` in the first two apps; pinecone-rag uses Pinecone's built-in `llama-text-embed-v2` instead. Answers come from `gpt-6.2-sol` by default.

## Repository layout

```
vector-database/
├── docs/              Sample document: the 2010 State of the Union address
├── embeddings-app/
├── rag-app/
└── pinecone-rag/
.agents/skills/        Agent skills used while building the apps (see below)
```

## Getting started

You need Python 3.10 or later and an [OpenAI API key](https://platform.openai.com/api-keys). pinecone-rag also needs a [Pinecone API key](https://app.pinecone.io).

Each app is self-contained, with its own dependencies and keys. To set one up:

```bash
cd vector-database/rag-app          # or embeddings-app, pinecone-rag
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                # then add your API keys to .env
```

Then follow that app's README:

- **embeddings-app:** `python embed.py "The quick brown fox"`
- **rag-app:** `python rag.py "What did the President say about jobs?"`
- **pinecone-rag:** `python cli.py ingest`, then `streamlit run chatbot.py`

Keep keys in `.env`, which git ignores. Never put real keys in `.env.example`, because that file is committed.

## How the RAG apps work

1. **Chunk.** Documents are split into chunks of at most 500 characters, with 50 characters of overlap. The splitter (LangChain's `RecursiveCharacterTextSplitter`) tries line breaks first, then sentence ends, then spaces.
2. **Embed and store.** Each chunk becomes a vector and goes into FAISS or Pinecone.
3. **Retrieve.** A question is embedded the same way, and the closest chunks are found (4 by default).
4. **Generate.** The chunks and the question go to the OpenAI model. It is told to answer only from those chunks, cite them like `[1]`, and say so when the answer isn't there.

## Tests

Each app has unit tests that need no API keys or network. They use fake embeddings, fake models and, for pinecone-rag, an in-memory stand-in for Pinecone.

```bash
cd vector-database/<app>
.venv/bin/python -m unittest -v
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
