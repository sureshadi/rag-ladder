"""Contract Q&A: retrieval-augmented answers over documents stored in Pinecone.

Modules:
    contract_chunker  one chunk per numbered top-level section for contract PDFs
    rag               retrieve, then generate an answer with OpenAI, citing the passages
"""
