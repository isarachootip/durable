"""Unit & API boundary tests for the Demo Dashboard web service."""
import os
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["AUTO_START_WORKER"] = "0"

from web.app import app  # noqa: E402
from web.schemas import StartOrderRequest  # noqa: E402


class WebApiBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_health_and_index_page(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})

        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("Durable Execution PoC", home.text)

    def test_static_assets_served(self) -> None:
        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

    def test_temporal_root_redirects_to_trailing_slash(self) -> None:
        resp = self.client.get("/temporal", follow_redirects=False)
        self.assertEqual(resp.status_code, 307)
        self.assertEqual(resp.headers["location"], "/temporal/")

    def test_start_order_validation_rejects_bad_payloads(self) -> None:
        bad_id = self.client.post("/api/orders", json={"order_id": "bad id!!", "amount": 100})
        self.assertEqual(bad_id.status_code, 422)

        bad_amt = self.client.post("/api/orders", json={"order_id": "A100", "amount": -5})
        self.assertEqual(bad_amt.status_code, 422)

        req = StartOrderRequest(order_id="A-100", amount=250.0)
        self.assertEqual(req.order_id, "A-100")

    def test_invalid_mock_system_rejected(self) -> None:
        resp = self.client.post("/api/mock/outage/unknown_sys", json={"down": True})
        self.assertEqual(resp.status_code, 422)

    def test_worker_status_endpoint(self) -> None:
        resp = self.client.get("/api/worker/status")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("running", body)
        self.assertIn("notify_bug", body)


if __name__ == "__main__":
    unittest.main()
