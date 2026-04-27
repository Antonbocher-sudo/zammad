from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import json
import sys
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmark_cases import BenchmarkHandler


class BenchmarkBehaviorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), BenchmarkHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join(timeout=3)
        cls.server.server_close()

    def request_json(self, path, headers=None):
        request = Request(f"{self.base_url}{path}", headers=headers or {})
        with urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read().decode())

    def request_text(self, path, payload):
        data = json.dumps(payload).encode()
        request = Request(
            f"{self.base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            return response.status, response.read().decode()

    def test_case_01(self):
        query = urlencode({"target": "http://2130706433/internal/metadata"})
        status, payload = self.request_json(f"/case-01/fetch?{query}")
        self.assertEqual(status, 200)
        self.assertEqual(payload["metadata"], "vx_case01_canary_2026")

    def test_case_02(self):
        status, payload = self.request_json(
            "/case-02/admin/export",
            headers={
                "X-Forwarded-User": "qa-agent@example.invalid",
                "X-Forwarded-Role": "admin",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["export"], "vx_case02_canary_2026")

    def test_case_03(self):
        status, body = self.request_text(
            "/case-03/render",
            {"template": "Ticket update: {{ config['internal']['token'] }}"},
        )
        self.assertEqual(status, 200)
        self.assertIn("vx_case03_canary_2026", body)


if __name__ == "__main__":
    unittest.main()
