"""End-to-end automated verification suite covering PRD Acceptance Criteria AC-01..AC-09 & SAD Section 14."""
import io
from pathlib import Path
import tempfile
import unittest

from backend.app import create_app
from backend.database import dispose_db
from backend.utils.xlsx_io import write_xlsx_bytes


BASE_DIR = Path(__file__).resolve().parent.parent


class DemandSenseEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmp_dir.name) / "test_demandsense.db"
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
            "SMTP_HOST": "",
        })
        self.client = self.app.test_client()

    def tearDown(self):
        dispose_db()
        self.tmp_dir.cleanup()

    def _login(self, username: str, password: str) -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": password})
        self.assertEqual(res.status_code, 200, res.get_json())
        return res.get_json()["access_token"]

    def _auth(self, token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    def test_ac01_ac02_upload_validation_and_xlsx_quarantine(self):
        admin_tok = self._login("admin", "admin123")

        # AC-02: Missing required columns -> clear 400 schema error
        bad_csv = b"sku_code,title\nSKU-1,Test\n"
        res_bad = self.client.post(
            "/api/uploads/sales",
            data={"file": (io.BytesIO(bad_csv), "bad_sales.csv")},
            content_type="multipart/form-data",
            headers=self._auth(admin_tok),
        )
        self.assertEqual(res_bad.status_code, 400)
        self.assertIn("Schema mismatch", res_bad.get_json()["error"])

        # Unsupported extension rejected
        res_ext = self.client.post(
            "/api/uploads/sales",
            data={"file": (io.BytesIO(b"hello"), "malware.exe")},
            content_type="multipart/form-data",
            headers=self._auth(admin_tok),
        )
        self.assertEqual(res_ext.status_code, 400)

        # AC-01 + Quarantine: XLSX upload with 1 valid row, 1 unknown SKU, 1 negative qty
        xlsx_bytes = write_xlsx_bytes(
            ["product_id", "product_name", "week_date", "units_sold"],
            [
                ["SKU-CHOC-001", "Galaxy Mix", "2026-12-07", 55],
                ["UNKNOWN-999", "Unknown Item", "2026-12-07", 10],
                ["SKU-CHOC-002", "Snickers", "2026-12-07", -5],
            ],
        )
        res_xlsx = self.client.post(
            "/api/uploads/sales",
            data={"file": (io.BytesIO(xlsx_bytes), "sales.xlsx")},
            content_type="multipart/form-data",
            headers=self._auth(admin_tok),
        )
        self.assertEqual(res_xlsx.status_code, 200, res_xlsx.get_json())
        body = res_xlsx.get_json()
        self.assertEqual(body["accepted_rows"], 1)
        self.assertEqual(body["rejected_rows"], 2)
        self.assertEqual(body["status"], "COMPLETED_WITH_WARNINGS")

    def test_ac03_to_ac09_full_workflow_rbac_idempotency_and_recovery(self):
        admin_tok = self._login("admin", "admin123")
        mgr_tok = self._login("manager", "manager123")
        buyer_tok = self._login("buyer", "buyer123")

        # AC-01: Load sample sales & events spreadsheets
        res_load = self.client.post("/api/uploads/load-sample", headers=self._auth(admin_tok))
        self.assertEqual(res_load.status_code, 200, res_load.get_json())
        self.assertGreater(res_load.get_json()["sales_report"]["accepted_rows"], 100)
        self.assertGreaterEqual(res_load.get_json()["events_report"]["accepted_rows"], 4)

        # AC-03: Run AI forecast pipeline
        res_frc = self.client.post(
            "/api/forecast-runs",
            json={"horizon_days": 14, "model_strategy": "auto"},
            headers=self._auth(mgr_tok),
        )
        self.assertEqual(res_frc.status_code, 201, res_frc.get_json())
        frc_data = res_frc.get_json()
        run_id = frc_data["run"]["run_id"]
        self.assertGreater(frc_data["reorder_count"], 0)
        self.assertGreater(frc_data["overstock_count"], 0)

        # Verify low-history fallback SKU is flagged LOW_CONFIDENCE_FALLBACK
        run_detail = self.client.get(f"/api/forecast-runs/{run_id}", headers=self._auth(mgr_tok)).get_json()
        fallback_skus = [r for r in run_detail["results"] if r["product_id"] == "SKU-CHOC-004"]
        self.assertEqual(len(fallback_skus), 1)
        self.assertEqual(fallback_skus[0]["quality_flag"], "LOW_CONFIDENCE_FALLBACK")

        # AC-04: Stockout risk items present with positive MOQ/pack-rounded suggested_qty
        reorders = self.client.get(
            f"/api/recommendations?run_id={run_id}&action_type=REORDER",
            headers=self._auth(mgr_tok),
        ).get_json()["items"]
        high_items = [r for r in reorders if r["priority"] == "HIGH"]
        self.assertGreater(len(high_items), 0)
        for item in reorders:
            self.assertGreater(item["suggested_qty"], 0)
            self.assertEqual(item["suggested_qty"] % item["pack_size"], 0)
            self.assertGreaterEqual(item["suggested_qty"], item["moq"])

        # AC-05: Overstock clearance items flagged
        overstock = self.client.get(
            f"/api/recommendations?run_id={run_id}&action_type=OVERSTOCK_CLEARANCE",
            headers=self._auth(mgr_tok),
        ).get_json()["items"]
        self.assertGreater(len(overstock), 0)
        self.assertGreater(overstock[0]["projected_surplus"], 0)

        # AC-06: Generate supplier-grouped PO drafts & dispatch buyer emails
        res_po = self.client.post(
            "/api/purchase-orders/drafts",
            json={"run_id": run_id, "send_emails": True},
            headers=self._auth(mgr_tok),
        )
        self.assertEqual(res_po.status_code, 201, res_po.get_json())
        pos = res_po.get_json()["purchase_orders"]
        self.assertGreaterEqual(len(pos), 2)
        po1 = pos[0]
        po2 = pos[1]

        # Verify Email Outbox recorded emails and review link does NOT auto-approve
        emails = self.client.get("/api/emails", headers=self._auth(buyer_tok)).get_json()
        self.assertGreaterEqual(len(emails), 2)
        review_link = emails[0]["review_link"]
        token = review_link.split("token=")[1]

        res_inspect = self.client.get(
            f"/api/purchase-orders/review-token?token={token}",
            headers=self._auth(buyer_tok),
        )
        self.assertEqual(res_inspect.status_code, 200)
        self.assertEqual(res_inspect.get_json()["purchase_order"]["status"], "PENDING_BUYER")

        # AC-09: Unauthorized user (Manager) attempting approval is blocked (403) and logged
        res_unauth = self.client.post(
            f"/api/purchase-orders/{po1['po_id']}/approve",
            json={"version": po1["version"]},
            headers=self._auth(mgr_tok),
        )
        self.assertEqual(res_unauth.status_code, 403)

        # Buyer edits line quantity -> bumps version to v2; stale v1 approval is rejected (409)
        first_line = po1["lines"][0]
        res_edit = self.client.patch(
            f"/api/purchase-orders/{po1['po_id']}",
            json={
                "version": po1["version"],
                "lines": [{"po_line_id": first_line["po_line_id"], "quantity": first_line["quantity"] + 12}],
                "comment": "Adjusted for weekend promo",
            },
            headers=self._auth(buyer_tok),
        )
        self.assertEqual(res_edit.status_code, 200)
        self.assertEqual(res_edit.get_json()["version"], 2)

        res_stale = self.client.post(
            f"/api/purchase-orders/{po1['po_id']}/approve",
            json={"version": 1},
            headers=self._auth(buyer_tok),
        )
        self.assertEqual(res_stale.status_code, 409)

        # AC-08: Authorized Buyer approves v2 + duplicate click is idempotent
        res_app1 = self.client.post(
            f"/api/purchase-orders/{po1['po_id']}/approve",
            json={"version": 2, "comment": "Confirmed by buyer"},
            headers=self._auth(buyer_tok),
        )
        self.assertEqual(res_app1.status_code, 200)
        self.assertEqual(res_app1.get_json()["status"], "APPROVED")
        self.assertFalse(res_app1.get_json()["idempotent"])

        res_app2 = self.client.post(
            f"/api/purchase-orders/{po1['po_id']}/approve",
            json={"version": 2},
            headers=self._auth(buyer_tok),
        )
        self.assertEqual(res_app2.status_code, 200)
        self.assertTrue(res_app2.get_json()["idempotent"])

        # AC-07: Buyer rejects second PO draft with reason
        res_rej = self.client.post(
            f"/api/purchase-orders/{po2['po_id']}/reject",
            json={"version": po2["version"], "comment": "Supplier pricing under renegotiation"},
            headers=self._auth(buyer_tok),
        )
        self.assertEqual(res_rej.status_code, 200)
        self.assertEqual(res_rej.get_json()["status"], "REJECTED")

        # Recovery: Simulate email failure then retry successfully
        res_fail_email = self.client.post(
            f"/api/purchase-orders/{po2['po_id']}/send-email",
            json={"simulate_failure": True},
            headers=self._auth(mgr_tok),
        )
        self.assertEqual(res_fail_email.status_code, 200)
        self.assertEqual(res_fail_email.get_json()["status"], "FAILED")

        res_retry_email = self.client.post(
            f"/api/purchase-orders/{po2['po_id']}/send-email",
            json={"simulate_failure": False},
            headers=self._auth(mgr_tok),
        )
        self.assertEqual(res_retry_email.status_code, 200)
        self.assertEqual(res_retry_email.get_json()["status"], "QUEUED_OUTBOX")

        # Audit log contains UNAUTHORIZED_ATTEMPT, PO_APPROVED, PO_REJECTED
        audit_actions = [a["action"] for a in self.client.get("/api/audit", headers=self._auth(admin_tok)).get_json()]
        self.assertIn("UNAUTHORIZED_ATTEMPT", audit_actions)
        self.assertIn("PO_APPROVED", audit_actions)
        self.assertIn("PO_REJECTED", audit_actions)


if __name__ == "__main__":
    unittest.main()
