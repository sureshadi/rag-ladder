-- Claims database schema. load_claims.py runs this on an empty database.
-- Dates are ISO text (YYYY-MM-DD); amounts are whole US dollars.
-- customers and policies point at each other, so those links are checked
-- at commit time (DEFERRABLE INITIALLY DEFERRED) rather than per insert.

CREATE TABLE customers (
    customer_id     TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    email           TEXT NOT NULL,
    phone           TEXT NOT NULL,
    country         TEXT NOT NULL,
    date_of_birth   TEXT NOT NULL,
    customer_since  TEXT NOT NULL,
    policy_id       TEXT NOT NULL
        REFERENCES policies (policy_id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE policies (
    policy_id       TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL
        REFERENCES customers (customer_id) DEFERRABLE INITIALLY DEFERRED,
    plan            TEXT NOT NULL,
    purchase_date   TEXT NOT NULL,
    start_date      TEXT NOT NULL,
    end_date        TEXT NOT NULL,
    trip_cost_usd   INTEGER NOT NULL,
    status          TEXT NOT NULL
);

CREATE TABLE policy_exclusions (
    policy_id       TEXT NOT NULL REFERENCES policies (policy_id),
    exclusion       TEXT NOT NULL,
    PRIMARY KEY (policy_id, exclusion)
);

CREATE TABLE claim_history (
    history_id      TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers (customer_id),
    claim_type      TEXT NOT NULL,
    transport_mode  TEXT NOT NULL,
    incident_date   TEXT NOT NULL,
    amount_usd      INTEGER NOT NULL,
    decision        TEXT NOT NULL
);

CREATE TABLE test_claims (
    claim_id        TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers (customer_id),
    policy_id       TEXT NOT NULL REFERENCES policies (policy_id),
    transport_mode  TEXT NOT NULL,
    incident_date   TEXT NOT NULL,
    filed_date      TEXT NOT NULL,
    amount_usd      INTEGER NOT NULL,
    description     TEXT NOT NULL
);

CREATE TABLE claim_documents (
    claim_id        TEXT NOT NULL REFERENCES test_claims (claim_id),
    document        TEXT NOT NULL,
    PRIMARY KEY (claim_id, document)
);

CREATE TABLE expected_decisions (
    claim_id           TEXT PRIMARY KEY REFERENCES test_claims (claim_id),
    expected_decision  TEXT NOT NULL
);

CREATE INDEX idx_claim_history_customer ON claim_history (customer_id);
CREATE INDEX idx_test_claims_customer   ON test_claims (customer_id);
CREATE INDEX idx_test_claims_policy     ON test_claims (policy_id);
