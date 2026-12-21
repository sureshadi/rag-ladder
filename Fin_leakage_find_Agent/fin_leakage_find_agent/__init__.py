"""fin_leakage_find_agent: retrieval-augmented generation over documents stored in Pinecone.

Modules:
    store             Pinecone storage: load and chunk files, upsert, search, list, delete.
    contract_chunker  One chunk per numbered top-level section for contract PDFs.
    rag               Retrieve, then generate an answer with OpenAI, citing the passages.

Used by cli.py (command line) and chatbot/app.py (Streamlit).
"""
