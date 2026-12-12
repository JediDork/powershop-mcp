import unittest
from datetime import date
from unittest.mock import AsyncMock, patch
from starlette.testclient import TestClient
import app

DAY = date(2025,1,1)
ROW = dict(startAt="2024-12-31T11:00:00Z", value="4.5")

class Tests(unittest.IsolatedAsyncioTestCase):
    def test_dst(self):
        for day, count in [(date(2025,4,6),25),(date(2025,9,28),23),(DAY,24)]:
            self.assertEqual(len(app.summarise([],day,day,True)["missing"]),count)

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            app.summarise([ROW,ROW],DAY,DAY)

    @patch("app.fetch", new_callable=AsyncMock)
    async def test_compare(self, fetch):
        fetch.return_value = [ROW]
        result = await app.compare_usage(DAY, DAY, 3.6)
        self.assertEqual(result["difference_percent"],-20)
        result = await app.compare_usage(DAY, date(2025,1,2), 3.6)
        self.assertFalse(result["comparison_available"])

    @patch("app.fetch", new_callable=AsyncMock)
    async def test_billing(self, fetch):
        fetch.return_value = dict(balance=345, id="secret")
        self.assertEqual(await app.billing_summary(),dict(balance_nzd=3.45, dates=None))

    def test_http(self):
        token = "x"*40
        with TestClient(app.protected(app.server.streamable_http_app(),token)) as c:
            self.assertEqual(c.post("/mcp").status_code,401)
            headers = {"Authorization":"Bearer "+token, "Host":"localhost:8000",
                       "Accept":"application/json, text/event-stream"}
            body = dict(jsonrpc="2.0", id=1, method="tools/list", params={})
            r = c.post("/mcp",json=body,headers=headers)
            self.assertEqual(len(r.json()["result"]["tools"]),4)
