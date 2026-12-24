"""Step 2 of ingestion: remove noise from the text that was read, and tidy tables.

    normalise_newlines  Windows and old Mac line endings -> '\\n'
    remove_boilerplate  drop blank lines and the per-page footer line of the sample contracts
    tidy_tables         layout table rows -> 'Label: value', wrapped values rejoined
"""

from __future__ import annotations

import re

from .read_contracts import Line

# A page's first line: "Fictional sample contract for training use only. ... NW-BSA-2027-0418 | Page 1"
BOILERPLATE = re.compile(r"^\s*Fictional sample contract for training use only\b")
TABLE_ROW = re.compile(r"^(\S.*?\S)\s{3,}(\S.*)$")  # "Rate plan      Nimbus Business ..."
CONTINUATION_INDENT = 10  # a wrapped table value starts far to the right


def normalise_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def remove_boilerplate(lines: list[Line]) -> list[Line]:
    """The lines that carry content: no blank lines, no repeated page boilerplate."""
    return [line for line in lines if line.text.strip() and not BOILERPLATE.match(line.text)]


def tidy_tables(lines: list[Line]) -> str:
    """Layout text to clean text: table rows become 'Label: value', wrapped values are rejoined."""
    out: list[str] = []
    in_table = False
    for line in lines:
        stripped = line.text.strip()
        indent = len(line.text) - len(line.text.lstrip())
        row = TABLE_ROW.match(stripped)
        if in_table and indent >= CONTINUATION_INDENT and out:
            out[-1] += " " + stripped  # second line of a wrapped table value
        elif row and indent < CONTINUATION_INDENT:
            out.append(f"{row.group(1)}: {row.group(2)}")
            in_table = True
        else:
            out.append(stripped)
            in_table = False
    return "\n".join(out)
