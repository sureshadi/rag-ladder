#!/usr/bin/env python3
"""Command line for Fin_leakage_find_Agent: invoice price checks and RAG over contracts in a vector database.

Run from the Fin_leakage_find_Agent folder: python -m app.cli --help
Also installed as the `fin-leakage` command (which does not work while the folder is in iCloud Drive).

    python -m app.cli items sync data/contracts/nimbus.json      # upload a contract's items for matching
    python -m app.cli check data/invoices/Nimbus_Invoice_2027-09_noncompliant.json --contract data/contracts/nimbus.json
                                             # match lines (SKU, fuzzy, vector search + LLM), then check prices
    python -m app.cli check ... --matches data/invoices/Nimbus_Invoice_2027-09_noncompliant.matches.json   # hand-written matches (no API keys)
    python -m app.cli check ... --json       # the full report as JSON
    python -m app.cli check data/invoices/Nimbus_Invoice_2027-09_noncompliant.pdf --contract data/contracts/Nimbus_Wireless_Acme_Agreement.pdf   # PDFs are read by OpenAI
    python -m app.cli extract data/invoices/Nimbus_Invoice_2027-09_noncompliant.pdf --kind invoice -o invoice.json   # save what was read, to review

    python -m app.cli ingest                 # chunk and upload the contract PDFs in data/contracts
    python -m app.cli ingest notes.md a.pdf  # upload specific files or folders
    python -m app.cli ask "When is payment due?"
    python -m app.cli ask                    # interactive mode
    python -m app.cli ask --carrier nimbus "What is the early termination fee?"
    python -m app.cli verify                 # would ingest change anything? (uploads nothing)
    python -m app.cli list                   # files stored in the vector database
    python -m app.cli delete notes.md        # remove a file's chunks
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from ingestion import config
    from ingestion import ask_contracts
    from ingestion import ingest_contracts, read_contracts
    from ingestion import vector_store
except ValueError as error:  # config.ConfigError: a setting in .env has a bad value
    sys.exit(f"Bad setting in .env: {error}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.cli",
        description="Check invoice unit prices against a contract, or ask questions about documents in the vector database."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="check an invoice's unit prices against a contract")
    check.add_argument("invoice", type=Path, help="invoice JSON or PDF file")
    check.add_argument("--contract", type=Path, required=True, help="contract JSON or PDF file")
    check.add_argument(
        "--matches", type=Path,
        help="JSON list of line matches to use instead of the matcher (no vector database or OpenAI calls)",
    )
    check.add_argument("--model", choices=ask_contracts.CHAT_MODELS, default=ask_contracts.DEFAULT_MODEL,
                       help="model for reading PDFs and for the LLM judge")
    check.add_argument("--json", action="store_true", help="print the full report as JSON")

    items = commands.add_parser("items", help="contract items in the vector database, used to match invoice lines")
    items_commands = items.add_subparsers(dest="items_command", required=True)
    sync = items_commands.add_parser("sync", help="upload a contract's items (and remove ones no longer in it)")
    sync.add_argument("contract", type=Path, help="contract JSON or PDF file")
    sync.add_argument("--model", choices=ask_contracts.CHAT_MODELS, default=ask_contracts.DEFAULT_MODEL, help="model for reading a PDF")

    extract = commands.add_parser("extract", help="read an invoice or contract PDF into JSON (uses OpenAI)")
    extract.add_argument("pdf", type=Path, help="PDF with a text layer")
    extract.add_argument("--kind", choices=("invoice", "contract"), required=True)
    extract.add_argument("-o", "--output", type=Path, help="write the JSON here (default: print it)")
    extract.add_argument("--model", choices=ask_contracts.CHAT_MODELS, default=ask_contracts.DEFAULT_MODEL)

    ingest = commands.add_parser("ingest", help="chunk files and upload them to the vector database")
    ingest.add_argument("paths", nargs="*", type=Path, help=f"files or folders (default {read_contracts.DOCS_DIR})")

    ask = commands.add_parser("ask", help="ask a question (omit it for interactive mode)")
    ask.add_argument("question", nargs="*")
    ask.add_argument("--k", type=int, default=ask_contracts.DEFAULT_K, help=f"chunks to retrieve (default {ask_contracts.DEFAULT_K})")
    ask.add_argument("--model", choices=ask_contracts.CHAT_MODELS, default=ask_contracts.DEFAULT_MODEL)
    ask.add_argument("--carrier", help="only search this carrier's contract, e.g. nimbus (case is ignored)")

    verify = commands.add_parser(
        "verify", help="check that ingesting would not change any chunks (reads the vector database, uploads nothing)"
    )
    verify.add_argument("paths", nargs="*", type=Path, help=f"files or folders (default {read_contracts.DOCS_DIR})")

    commands.add_parser("list", help="list files stored in the vector database")

    delete = commands.add_parser("delete", help="remove a file's chunks from the vector database")
    delete.add_argument("name", help="file name as shown by 'list'")

    args = parser.parse_args(argv)
    if args.command == "ask" and args.k < 1:
        parser.error("--k must be at least 1")
    return args


def check_keys(needed: tuple[str, ...]) -> None:
    missing = [name for name in config.missing_keys() if name in needed]
    if missing:
        raise SystemExit(
            f"Missing {', '.join(missing)}.\n"
            "Copy .env.example to .env and fill in your keys, or export them in your shell."
        )


def cmd_ingest(kb: vector_store.Store, paths: list[Path]) -> int:
    files = read_contracts.find_files(paths or [read_contracts.DOCS_DIR])
    if not files:
        print("No .txt, .md or .pdf files found.", file=sys.stderr)
        return 1
    failed = 0
    for path in files:
        print(f"{path.name}:")
        try:
            count = ingest_contracts.ingest_file(kb, path.name, path.read_bytes(), progress=lambda m: print(f"  {m}"))
            print(f"  Done: {count} chunks")
        except ValueError as error:
            failed += 1
            print(f"  Skipped: {error}", file=sys.stderr)
    return 1 if failed else 0


def preview(ids: list[str], limit: int = 5) -> str:
    shown = ", ".join(ids[:limit])
    return shown + (f" (+{len(ids) - limit} more)" if len(ids) > limit else "")


def cmd_verify(kb: vector_store.Store, paths: list[Path]) -> int:
    """Compare local chunking with Pinecone, file by file. Exit code 1 if anything differs."""
    files = read_contracts.find_files(paths or [read_contracts.DOCS_DIR])
    if not files:
        print("No .txt, .md or .pdf files found.", file=sys.stderr)
        return 1
    checks = ingest_contracts.verify_files(kb, [(path.name, path.read_bytes()) for path in files])
    for check in checks:
        local, stored = len(check.local_ids), len(check.stored_ids)
        if check.error:
            print(f"ERROR     {check.name}: {check.error}")
        elif check.ok:
            print(f"OK        {check.name}: {local} chunks, same IDs as in the vector DB")
        elif not check.stored_ids:
            print(f"NOT STORED {check.name}: {local} chunks locally, none in the vector DB")
        else:
            print(f"DIFFERS   {check.name}: {local} chunks locally, {stored} in the vector DB")
            if check.missing:
                print(f"            ingest would add:    {preview(check.missing)}")
            if check.extra:
                print(f"            ingest would remove: {preview(check.extra)}")
    failed = sum(not c.ok for c in checks)
    print(f"\n{len(checks) - failed} of {len(checks)} files match the vector DB." + ("" if not failed else " Run ingest to update the rest."))
    return 1 if failed else 0


def cmd_list(kb: vector_store.Store) -> int:
    sources = kb.list_sources()
    if not sources:
        print("No files stored yet. Run: python -m app.cli ingest")
    for name, count in sources.items():
        print(f"{count:>5} chunks  {name}")
    return 0


def resolve_carrier(kb: vector_store.Store, name: str | None) -> str | None:
    """Match a carrier name case-insensitively against the stored carriers."""
    if not name:
        return None
    carriers = kb.list_carriers()
    for carrier in carriers:
        if carrier.lower() == name.strip().lower():
            return carrier
    available = ", ".join(carriers) if carriers else "none stored yet"
    raise SystemExit(f"Unknown carrier '{name}'. Available carriers: {available}")


def cmd_ask(kb: vector_store.Store, args: argparse.Namespace) -> int:
    import openai

    carrier = resolve_carrier(kb, args.carrier)
    llm = ask_contracts.make_llm(args.model)
    if carrier:
        print(f"Searching only the {carrier} contract.")

    def ask(question: str, history: list[dict]) -> bool:
        try:
            answer = ask_contracts.answer_question(kb, llm, question, args.k, history, carrier=carrier)
        except openai.OpenAIError as error:
            print(f"Error from OpenAI: {error}", file=sys.stderr)
            return False
        print(ask_contracts.format_answer(answer))
        history += ask_contracts.history_turns(answer, carrier)
        return True

    question = " ".join(args.question).strip()
    if question:
        return 0 if ask(question, []) else 1

    history: list[dict] = []
    print(f"Ask about your documents ({args.model}). Empty line or Ctrl+D to quit.")
    while True:
        try:
            question = input("\nquestion> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not question:
            return 0
        ask(question, history)


def make_matcher(model: str):
    """A Matcher that connects to Pinecone and OpenAI only when a line needs them."""
    from ingestion import sync_contract_items
    from tools import matching

    def item_index():
        check_keys(("PINECONE_API_KEY",))
        return sync_contract_items.ItemIndex(vector_store.connect().index)

    def judge():
        check_keys(("OPENAI_API_KEY",))
        return matching.make_llm_judge(ask_contracts.make_llm(model))

    return lambda contract: matching.Matcher(contract, items=item_index, judge=judge)


def make_extractor(model: str):
    """Reads PDFs with OpenAI; the model is created on the first PDF only."""
    from tools import extract

    llm = None

    def extractor(path: Path, kind: str):
        nonlocal llm
        if llm is None:
            check_keys(("OPENAI_API_KEY",))
            llm = ask_contracts.make_llm(model)
        return extract.extract_pdf(path, kind, llm)

    return extractor


def cmd_extract(args: argparse.Namespace) -> int:
    from tools.extract import ExtractionError

    try:
        document = make_extractor(args.model)(args.pdf, args.kind)
    except (OSError, ValueError, ExtractionError) as error:
        print(f"Could not read {args.pdf.name}: {error}", file=sys.stderr)
        return 1
    text = document.model_dump_json(indent=2)
    if args.output:
        args.output.write_text(text + "\n")
        print(f"Wrote {args.output}")
    else:
        print(text)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Match the invoice's lines (unless --matches is given), then price-check them."""
    from pydantic import ValidationError

    from tools import report
    from tools.extract import ExtractionError
    from tools.matching import MatchingError

    try:
        result = report.check_files(
            args.invoice, args.contract, args.matches,
            make_matcher=None if args.matches else make_matcher(args.model),
            extractor=make_extractor(args.model),
        )
    except (OSError, ValidationError, ValueError, MatchingError, ExtractionError) as error:
        print(f"Could not check the invoice: {error}", file=sys.stderr)
        return 1
    print(result.model_dump_json(indent=2) if args.json else report.format_text(result))
    return 0


def cmd_items_sync(args: argparse.Namespace) -> int:
    from pydantic import ValidationError

    from ingestion import sync_contract_items
    from tools import report
    from tools.extract import ExtractionError

    try:
        contract = report.load_contract(args.contract, make_extractor(args.model))
    except (OSError, ValidationError, ValueError, ExtractionError) as error:
        print(f"Could not read the contract: {error}", file=sys.stderr)
        return 1
    check_keys(("PINECONE_API_KEY",))
    try:
        index = sync_contract_items.ItemIndex(vector_store.connect().index)
    except Exception as error:
        print(f"Could not connect to the vector database: {error}", file=sys.stderr)
        return 1
    index.sync(contract, progress=print)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "check":
        return cmd_check(args)
    if args.command == "items":
        return cmd_items_sync(args)
    if args.command == "extract":
        return cmd_extract(args)
    check_keys(config.REQUIRED_KEYS if args.command == "ask" else ("PINECONE_API_KEY",))
    try:
        kb = vector_store.connect()
    except Exception as error:
        print(f"Could not connect to the vector database: {error}", file=sys.stderr)
        return 1

    if args.command == "ingest":
        return cmd_ingest(kb, args.paths)
    if args.command == "list":
        return cmd_list(kb)
    if args.command == "verify":
        return cmd_verify(kb, args.paths)
    if args.command == "delete":
        ingest_contracts.remove_file(kb, args.name)
        print(f"Deleted {args.name} (the vector database may take a few seconds to apply it).")
        return 0
    return cmd_ask(kb, args)


if __name__ == "__main__":
    sys.exit(main())
