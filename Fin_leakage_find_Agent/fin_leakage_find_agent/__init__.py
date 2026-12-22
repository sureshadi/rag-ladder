"""fin_leakage_find_agent: find money leaking through vendor invoices that do not match their contracts.

Packages:
    invoice  check each invoice line's unit price against the contract (fin_leakage_find_agent.invoice)
    rag      ask questions about contracts stored in Pinecone (fin_leakage_find_agent.rag)
    app      the Streamlit chatbot

Shared modules:
    config   settings from .env, with defaults and validation
    store    Pinecone storage: load and chunk files, upsert, search, list, delete
    cli      the command line (installed as `fin-leakage`; also `python cli.py`)
"""
