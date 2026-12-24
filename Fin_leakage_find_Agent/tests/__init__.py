"""Tests for Fin_leakage_find_Agent.

Some settings can be changed in .env (see ingestion/config.py). The tests pin them to the
defaults before the ingestion modules are imported, so a customised .env cannot change test results.
python-dotenv does not override variables that are already set.
"""

import os

from ingestion import config

os.environ.update(config.DEFAULTS)
config.SETTINGS = config.read()
