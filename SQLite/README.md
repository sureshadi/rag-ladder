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

Run these after a load to confirm everything arrived and every link is valid. The output shows the current data:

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

Output:

```text
table_name          row_count
------------------  ---------
customers           50
policies            50
policy_exclusions   250
claim_history       46
test_claims         11
claim_documents     17
expected_decisions  11

integrity_check
---------------
ok

(foreign_key_check: no rows)
```

## Example queries

The outputs below come from the current data files. They show only counts, totals, claim IDs, plan names, dates and decisions; queries that return customer details are shown without their output.

**Past claims approved and denied, with totals:**

```sql
SELECT decision, COUNT(*) AS claims, SUM(amount_usd) AS total_usd
FROM claim_history
GROUP BY decision
ORDER BY claims DESC;
```

Output:

```text
decision  claims  total_usd
--------  ------  ---------
APPROVED  34      24800
DENIED    12      13320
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

Output:

```text
claim_id  plan                     transport_mode  amount_usd  docs  expected_decision
--------  -----------------------  --------------  ----------  ----  -----------------
C-101     SafeJourney Multi-Modal  Air             220         1     APPROVE
C-102     SafeJourney Multi-Modal  Rail            1200        2     APPROVE
C-103     SafeJourney Multi-Modal  Bus             400         2     DENY
C-104     SafeJourney Multi-Modal  Cruise/Ferry    18000       2     ESCALATE
C-105     SafeJourney Multi-Modal  Air             900         1     ESCALATE
C-106     SafeJourney Multi-Modal  Rental car      1500        1     DENY
C-107     SafeJourney Multi-Modal  Air             3200        2     ESCALATE
C-108     SafeJourney Multi-Modal  Rail            300         2     ESCALATE
C-109     SafeJourney Multi-Modal  Cruise/Ferry    150         1     DENY
C-110     SafeJourney Multi-Modal  Bus             200         2     DENY
C-111     SafeJourney Multi-Modal  Air             1400        1     ESCALATE
```

**What one claim's policy doesn't cover:**

```sql
SELECT t.claim_id, x.exclusion
FROM test_claims t
JOIN policy_exclusions x USING (policy_id)
WHERE t.claim_id = 'C-103';
```

Output:

```text
claim_id  exclusion
--------  ------------------------------------
C-103     duplicate claims
C-103     extreme sports
C-103     intoxication
C-103     pre-existing medical conditions
C-103     travel against a government advisory
```

**Customers with more than one past claim:**

```sql
SELECT customer_id, COUNT(*) AS past_claims, SUM(amount_usd) AS total_usd
FROM claim_history
GROUP BY customer_id
HAVING COUNT(*) > 1
ORDER BY past_claims DESC;
```

Output not shown, because it lists customer IDs. On the current data it returns 7 customers; the most claims by one customer is 5.

**Whether each incident happened while the policy was active:**

```sql
SELECT t.claim_id, t.incident_date, p.start_date, p.end_date,
       t.incident_date BETWEEN p.start_date AND p.end_date AS within_cover
FROM test_claims t
JOIN policies p USING (policy_id)
ORDER BY t.claim_id;
```

Output:

```text
claim_id  incident_date  start_date  end_date    within_cover
--------  -------------  ----------  ----------  ------------
C-101     2026-10-02     2026-08-15  2027-08-14  1
C-102     2026-09-20     2026-08-15  2027-08-14  1
C-103     2026-08-10     2026-09-01  2027-08-31  0
C-104     2026-09-30     2026-08-15  2027-08-14  1
C-105     2026-09-25     2026-08-15  2027-08-14  1
C-106     2026-09-12     2026-08-15  2027-08-14  1
C-107     2026-10-03     2026-08-15  2027-08-14  1
C-108     2026-10-08     2026-08-15  2027-08-14  1
C-109     2026-06-01     2026-01-01  2026-12-31  1
C-110     2026-09-14     2026-08-15  2027-08-14  1
C-111     2026-10-07     2026-08-15  2027-08-14  1
```

**Days between the incident and filing the claim, longest first:**

```sql
SELECT claim_id, incident_date, filed_date,
       CAST(julianday(filed_date) - julianday(incident_date) AS INTEGER) AS days_to_file
FROM test_claims
ORDER BY days_to_file DESC;
```

Output:

```text
claim_id  incident_date  filed_date  days_to_file
--------  -------------  ----------  ------------
C-109     2026-06-01     2026-09-29  120
C-103     2026-08-10     2026-09-03  24
C-102     2026-09-20     2026-09-28  8
C-104     2026-09-30     2026-10-06  6
C-105     2026-09-25     2026-10-01  6
C-106     2026-09-12     2026-09-18  6
C-101     2026-10-02     2026-10-05  3
C-108     2026-10-08     2026-10-10  2
C-110     2026-09-14     2026-09-16  2
C-111     2026-10-07     2026-10-09  2
C-107     2026-10-03     2026-10-04  1
```

**Expected decisions per transport mode:**

```sql
SELECT t.transport_mode, e.expected_decision, COUNT(*) AS claims
FROM test_claims t
JOIN expected_decisions e USING (claim_id)
GROUP BY t.transport_mode, e.expected_decision
ORDER BY t.transport_mode, claims DESC;
```

Output:

```text
transport_mode  expected_decision  claims
--------------  -----------------  ------
Air             ESCALATE           3
Air             APPROVE            1
Bus             DENY               2
Cruise/Ferry    ESCALATE           1
Cruise/Ferry    DENY               1
Rail            ESCALATE           1
Rail            APPROVE            1
Rental car      DENY               1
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
