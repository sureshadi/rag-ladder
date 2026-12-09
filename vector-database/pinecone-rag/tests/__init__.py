"""Tests for pinecone-rag.

Some settings can be changed in .env (see pinecone_rag/config.py). The tests pin them to the
defaults before store.py and rag.py are imported, so a customised .env cannot change test results.
python-dotenv does not override variables that are already set.
"""

import os

from pinecone_rag import config

os.environ.update(config.DEFAULTS)
config.SETTINGS = config.read()
