"""Ingestion: turn contract files into searchable chunks in Pinecone, and answer questions over them.

The steps, in order:
    read_contracts       1. get the text out of .txt, .md and .pdf files
    clean_contracts      2. remove page boilerplate and blank lines, tidy tables into "Label: value"
    chunk_contracts      3. one chunk per numbered contract section, or size-based chunks for other files
    ingest_contracts     4. upload the chunks, replacing a file's previous version; verify; remove

Supporting modules:
    vector_store         the Pinecone index: connect, upsert, delete, list, search
    sync_contract_items  contract line items in their own namespace, for matching invoice lines
    ask_contracts        retrieve the closest chunks, then have OpenAI answer from them, citing the passages
"""
