# Claims database (SQLite)

This folder turns travel-insurance claims data from JSON files into a local SQLite database, `claims.db`, so it can be queried with SQL. It uses only Python's standard library (`sqlite3`, `json`), so there is nothing to install.

**The data is never committed.** The JSON files in `data/` and the database contain personal information. [.gitignore](.gitignore) keeps `data/`, `*.db`, `*.csv`, `*.xlsx` and similar files out of git.

## Build the database

Put the five JSON files in `data/`, then:

```bash
cd SQLite
python3 load_claims.py                        # build or rebuild claims.db from data/*.json
python3 load_claims.py --data other/ --db other.db   # other folder or output file
```

Each run rebuilds the database from scratch in a temporary file, so a failed run leaves the previous `claims.db` unchanged. A record that is missing a field, or that points to a missing customer or policy, stops the load with an error.

[schema.sql](schema.sql) defines seven tables. Lists inside a record, such as a policy's exclusions or a claim's documents, become rows in their own table:

| Table | Key | Links to | From |
|---|---|---|---|
| `customers` | `customer_id` | `policies` | `customers.json` |
| `policies` | `policy_id` | `customers` | `policies.json` |
| `policy_exclusions` | `policy_id`, `exclusion` | `policies` | the `exclusions` list in `policies.json` |
| `claim_history` | `history_id` | `customers` | `claim_history.json` |
| `test_claims` | `claim_id` | `customers`, `policies` | `test_claims.json` |
| `claim_documents` | `claim_id`, `document` | `test_claims` | the `documents` list in `test_claims.json` |
| `expected_decisions` | `claim_id` | `test_claims` | `expected_decisions.json` |

## Run queries

Pick whichever tool suits you:

- **Terminal:** `sqlite3` comes with macOS.
  ```bash
  sqlite3 -header -column claims.db
  ```
  End each SQL statement with `;`. `.tables` lists the tables, `.schema test_claims` shows a table's columns, and `.quit` exits.
- **DB Browser for SQLite:** `open -a "DB Browser for SQLite" claims.db` opens the database. Install it with `brew install --cask db-browser-for-sqlite` if needed. Write SQL in the **Execute SQL** tab and press ⌘↵ to run it.
- **Python:**
  ```python
  import sqlite3

  conn = sqlite3.connect("claims.db")
  for row in conn.execute("SELECT decision, COUNT(*) FROM claim_history GROUP BY decision"):
      print(row)
  conn.close()
  ```

## Check the database

Run these after a load to confirm everything arrived and every link is valid:

```sql
-- Rows per table: should match the number of records in each JSON file
SELECT 'customers' AS table_name, COUNT(*) AS row_count FROM customers
UNION ALL SELECT 'policies',           COUNT(*) FROM policies
UNION ALL SELECT 'policy_exclusions',  COUNT(*) FROM policy_exclusions
UNION ALL SELECT 'claim_history',      COUNT(*) FROM claim_history
UNION ALL SELECT 'test_claims',        COUNT(*) FROM test_claims
UNION ALL SELECT 'claim_documents',    COUNT(*) FROM claim_documents
UNION ALL SELECT 'expected_decisions', COUNT(*) FROM expected_decisions;

-- The file is not damaged: returns "ok"
PRAGMA integrity_check;

-- Every customer, policy and claim link points to a real row: returns nothing
PRAGMA foreign_key_check;
```

## Example queries

**Past claims approved and denied, with totals:**

```sql
SELECT decision, COUNT(*) AS claims, SUM(amount_usd) AS total_usd
FROM claim_history
GROUP BY decision
ORDER BY claims DESC;
```

**Each test claim with its plan, number of documents and expected decision:**

```sql
SELECT t.claim_id, p.plan, t.transport_mode, t.amount_usd,
       (SELECT COUNT(*) FROM claim_documents d WHERE d.claim_id = t.claim_id) AS docs,
       e.expected_decision
FROM test_claims t
JOIN policies p USING (policy_id)
LEFT JOIN expected_decisions e USING (claim_id)
ORDER BY t.claim_id;
```

**What one claim's policy doesn't cover:**

```sql
SELECT t.claim_id, x.exclusion
FROM test_claims t
JOIN policy_exclusions x USING (policy_id)
WHERE t.claim_id = 'C-103';
```

**Customers with more than one past claim:**

```sql
SELECT customer_id, COUNT(*) AS past_claims, SUM(amount_usd) AS total_usd
FROM claim_history
GROUP BY customer_id
HAVING COUNT(*) > 1
ORDER BY past_claims DESC;
```

**Whether each incident happened while the policy was active:**

```sql
SELECT t.claim_id, t.incident_date, p.start_date, p.end_date,
       t.incident_date BETWEEN p.start_date AND p.end_date AS within_cover
FROM test_claims t
JOIN policies p USING (policy_id)
ORDER BY t.claim_id;
```

**Days between the incident and filing the claim, longest first:**

```sql
SELECT claim_id, incident_date, filed_date,
       CAST(julianday(filed_date) - julianday(incident_date) AS INTEGER) AS days_to_file
FROM test_claims
ORDER BY days_to_file DESC;
```

**Expected decisions per transport mode:**

```sql
SELECT t.transport_mode, e.expected_decision, COUNT(*) AS claims
FROM test_claims t
JOIN expected_decisions e USING (claim_id)
GROUP BY t.transport_mode, e.expected_decision
ORDER BY t.transport_mode, claims DESC;
```

## Things to know

- **Dates are ISO text** (`2026-08-01`). They sort and compare correctly as text, so `BETWEEN` and `ORDER BY` work, and SQLite's date functions such as `julianday` and `date` understand them.
- **Amounts are whole US dollars** (`INTEGER`).
- **Decision words differ between tables.** `claim_history.decision` uses `APPROVED` / `DENIED`, while `expected_decisions.expected_decision` uses `APPROVE` / `DENY` / `ESCALATE`. Values are stored exactly as they appear in the files, so map one to the other before comparing them.
- **`customers` holds personal information** (names, emails, phone numbers, dates of birth). Check query results before pasting them anywhere outside your machine.

## Tests

```bash
python3 -m unittest -v
```

The tests in `tests/` build databases from small made-up records, so they don't need the real data. They are also run by `./run_tests.sh` in the repository root.
