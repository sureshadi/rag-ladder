"""Tests for load_claims.py, using small made-up records (no real data)."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import load_claims


def sample_data():
    return {
        "customers.json": [
            {"customer_id": "CU-1", "name": "Test Person", "email": "t@example.com",
             "phone": "+1-555-0100", "country": "USA", "date_of_birth": "1990-01-01",
             "customer_since": "2020-01-01", "policy_id": "P-1"},
        ],
        "policies.json": [
            {"policy_id": "P-1", "customer_id": "CU-1", "plan": "Basic",
             "purchase_date": "2026-01-01", "start_date": "2026-02-01",
             "end_date": "2026-03-01", "trip_cost_usd": 1200, "status": "active",
             "exclusions": ["war", "pre-existing conditions"]},
        ],
        "claim_history.json": [
            {"history_id": "H-1", "customer_id": "CU-1", "claim_type": "Trip delay",
             "transport_mode": "Air", "incident_date": "2025-05-01",
             "amount_usd": 300, "decision": "APPROVED"},
        ],
        "test_claims.json": [
            {"claim_id": "C-1", "customer_id": "CU-1", "policy_id": "P-1",
             "transport_mode": "Rail", "incident_date": "2026-02-10",
             "filed_date": "2026-02-12", "amount_usd": 450,
             "documents": ["receipts", "itinerary"], "description": "Delayed train."},
        ],
        "expected_decisions.json": [
            {"claim_id": "C-1", "expected_decision": "APPROVE"},
        ],
    }


class LoadClaimsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.data = sample_data()

    def tearDown(self):
        self.tmp.cleanup()

    def write_data(self):
        for name, records in self.data.items():
            (self.dir / name).write_text(json.dumps(records))

    def build(self):
        self.write_data()
        return load_claims.build(self.dir, self.dir / "claims.db")

    def query(self, sql):
        conn = sqlite3.connect(self.dir / "claims.db")
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def test_row_counts(self):
        counts = self.build()
        self.assertEqual(counts, {
            "customers": 1, "policies": 1, "claim_history": 1, "test_claims": 1,
            "expected_decisions": 1, "policy_exclusions": 2, "claim_documents": 2,
        })

    def test_lists_become_child_rows(self):
        self.build()
        self.assertEqual(
            self.query("SELECT exclusion FROM policy_exclusions ORDER BY exclusion"),
            [("pre-existing conditions",), ("war",)])
        self.assertEqual(
            self.query("SELECT document FROM claim_documents ORDER BY document"),
            [("itinerary",), ("receipts",)])

    def test_values_keep_their_types(self):
        self.build()
        self.assertEqual(
            self.query("SELECT amount_usd, typeof(amount_usd), incident_date FROM test_claims"),
            [(450, "integer", "2026-02-10")])

    def test_broken_link_is_rejected_and_old_db_kept(self):
        self.build()
        self.data["claim_history.json"][0]["customer_id"] = "CU-404"
        self.write_data()
        with self.assertRaises(sqlite3.IntegrityError):
            load_claims.build(self.dir, self.dir / "claims.db")
        # The earlier good database is untouched and no temp file is left.
        self.assertEqual(self.query("SELECT customer_id FROM claim_history"), [("CU-1",)])
        self.assertFalse((self.dir / "claims.db.tmp").exists())

    def test_missing_field_is_reported(self):
        del self.data["policies.json"][0]["status"]
        with self.assertRaisesRegex(ValueError, r"policies.json record 1: missing \['status'\]"):
            self.build()
        self.assertFalse((self.dir / "claims.db").exists())

    def test_rebuild_replaces_old_rows(self):
        self.build()
        self.data["claim_history.json"][0]["amount_usd"] = 999
        self.build()
        self.assertEqual(self.query("SELECT amount_usd FROM claim_history"), [(999,)])


if __name__ == "__main__":
    unittest.main()
