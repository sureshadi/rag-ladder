#!/usr/bin/env python3
"""Run the command line from this folder: python cli.py --help (the same as the `fin-leakage` command)."""

import sys

from fin_leakage_find_agent.cli import main

if __name__ == "__main__":
    sys.exit(main())
