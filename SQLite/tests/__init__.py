"""Tests for the SQLite folder.

Some settings can be changed in .env (see config.py). The tests pin them to the defaults
before claims_sql is imported, so a customised .env cannot change test results.
Variables that are already set are never overridden by .env.
"""

import os

import config

os.environ.update(config.DEFAULTS)
