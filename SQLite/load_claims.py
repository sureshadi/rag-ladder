"""Build claims.db from the JSON files in data/.

Usage: python load_claims.py [--data DIR] [--db PATH]

Every run rebuilds the database from scratch. The load happens in a
temporary file inside one transaction with foreign keys on; the old
database is only replaced once everything has loaded and committed.
"""

import argparse
import json
import os
import sqlite3
from pathlib import Path

import config

HERE = Path(__file__).resolve().parent
SCHEMA = HERE / "schema.sql"

# table name -> (json file, columns copied straight from each record)
TABLES = {
    "customers": ("customers.json", [
        "customer_id", "name", "email", "phone", "country",
        "date_of_birth", "customer_since", "policy_id"]),
    "policies": ("policies.json", [
        "policy_id", "customer_id", "plan", "purchase_date", "start_date",
        "end_date", "trip_cost_usd", "status"]),
    "claim_history": ("claim_history.json", [
        "history_id", "customer_id", "claim_type", "transport_mode",
        "incident_date", "amount_usd", "decision"]),
    "test_claims": ("test_claims.json", [
        "claim_id", "customer_id", "policy_id", "transport_mode",
        "incident_date", "filed_date", "amount_usd", "description"]),
    "expected_decisions": ("expected_decisions.json", [
        "claim_id", "expected_decision"]),
}

# child table -> (parent table, parent key, list field, child column)
LIST_TABLES = {
    "policy_exclusions": ("policies", "policy_id", "exclusions", "exclusion"),
    "claim_documents": ("test_claims", "claim_id", "documents", "document"),
}


def read_records(data_dir: Path, filename: str) -> list[dict]:
    path = data_dir / filename
    with open(path, encoding="utf-8") as f:
        records = json.load(f)
    if not isinstance(records, list):
        raise ValueError(f"{path}: expected a JSON list of records")
    return records


def insert(conn, table, columns, rows):
    placeholders = ", ".join("?" for _ in columns)
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
    conn.executemany(sql, rows)


def load(conn: sqlite3.Connection, data_dir: Path) -> dict[str, int]:
    """Create the schema and load every file into an empty connection."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))

    records = {t: read_records(data_dir, f) for t, (f, _) in TABLES.items()}
    with conn:  # one transaction: commit on success, roll back on any error
        for table, (filename, columns) in TABLES.items():
            rows = []
            for n, rec in enumerate(records[table], 1):
                missing = [c for c in columns if c not in rec]
                if missing:
                    raise ValueError(f"{filename} record {n}: missing {missing}")
                rows.append([rec[c] for c in columns])
            insert(conn, table, columns, rows)

        for child, (parent, key, field, column) in LIST_TABLES.items():
            rows = [(rec[key], item)
                    for rec in records[parent] for item in rec.get(field, [])]
            insert(conn, child, [key, column], rows)

    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in [*TABLES, *LIST_TABLES]}


def build(data_dir: Path, db_path: Path) -> dict[str, int]:
    tmp = db_path.with_name(db_path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    try:
        counts = load(conn, data_dir)
    except Exception:
        conn.close()
        tmp.unlink(missing_ok=True)
        raise
    conn.close()
    os.replace(tmp, db_path)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=HERE / "data")
    parser.add_argument("--db", type=Path, default=config.claims_db(),
                        help="output file (default %(default)s, from CLAIMS_DB in .env)")
    args = parser.parse_args()

    counts = build(args.data, args.db)
    print(f"Built {args.db}")
    for table, n in counts.items():
        print(f"  {table:<20} {n:>4} rows")


if __name__ == "__main__":
    main()
