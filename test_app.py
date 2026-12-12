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
            lan = dict(headers, Host="192.0.2.10:8020")
            self.assertEqual(c.post("/mcp",json=body,headers=lan).status_code,421)
            settings = app.server.settings.transport_security
            with patch.object(settings, "allowed_hosts", list(settings.allowed_hosts)), patch.dict(
                app.os.environ, MCP_ALLOWED_HOSTS="192.0.2.10:8020"
            ):
                app.configure_hosts(settings)
                self.assertEqual(c.post("/mcp",json=body,headers=lan).status_code,200)
                self.assertEqual(c.post("/mcp",json=body,headers=dict(lan, Origin="")).status_code,200)
                self.assertEqual(c.post("/mcp",json=body,headers=dict(lan, Origin="http://localhost:8020")).status_code,200)
                self.assertEqual(c.post("/mcp",json=body,headers=dict(lan, Origin="https://untrusted.invalid")).status_code,403)
            r = c.post("/mcp",json=body,headers=headers)
            self.assertIn("complete_login", [t["name"] for t in r.json()["result"]["tools"]])

class LoginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for item in (patch.object(app, "STORE", app.Path(self.tmp.name)/"session.json"),
                     patch.dict(app.os.environ, {"POWERSHOP_EMAIL":"test@example.invalid"}, clear=True),
                     patch.object(app,"PowershopAPIClient",return_value=AsyncMock())):
            item.start()
            self.addCleanup(item.stop)
        self.api = app.PowershopAPIClient.return_value
        self.api.send_otp.return_value = "journey"
        self.api.refresh_token = "mock-token"
        self.api.get_account_info.return_value = {"viewer":{"accounts":[
            {"number":"A","properties":[{"id":"P"}]}]}}

    async def test_redeploy(self):
        await app.environment_login()
        await app.environment_login()
        self.api.send_otp.assert_awaited_once()
        app.os.environ["POWERSHOP_OTP"] = "001234"
        await app.environment_login()
        await app.environment_login()
        self.api.verify_otp.assert_awaited_once_with("test@example.invalid","001234","journey")
        self.assertEqual(app.json.loads(app.STORE.read_text())["property"], "P")
        self.assertFalse(app.STORE.with_name("pending.json").exists())
        self.assertEqual(app.STORE.stat().st_mode & 0o777, 0o600)

    async def test_rejected_code(self):
        await app.environment_login()
        app.os.environ["POWERSHOP_OTP"] = "001234"
        self.api.verify_otp.side_effect = RuntimeError("invalid")
        await app.environment_login()
        await app.environment_login()
        self.api.verify_otp.assert_awaited_once()
        self.assertFalse(app.STORE.exists())
        app.os.environ.update(POWERSHOP_OTP="", POWERSHOP_REQUEST_ID="2")
        await app.environment_login()
        self.assertEqual(self.api.send_otp.await_count,2)

    async def test_multiple_properties(self):
        self.api.get_account_info.return_value["viewer"]["accounts"][0]["properties"].append({"id":"Q"})
        await app.environment_login()
        app.os.environ["POWERSHOP_OTP"] = "001234"
        await app.environment_login()
        self.assertFalse(app.STORE.exists())

    async def test_mcp_login(self):
        await app.environment_login()
        from contextlib import redirect_stderr
        from io import StringIO
        log = StringIO()
        with redirect_stderr(log):
            result = await app.server.call_tool("complete_login", {"code":"001234"})
        self.assertIn("session_saved", str(result))
        self.assertNotIn("001234", str(result)+log.getvalue()+app.STORE.read_text())
        self.assertNotIn("mock-token", str(result)+log.getvalue())
        self.assertEqual((await app.complete_login("001234"))["status"],"already_configured")
        self.api.verify_otp.assert_awaited_once_with("test@example.invalid","001234","journey")

    async def test_no_pending_or_wrong_email(self):
        await app.complete_login("001234")
        await app.environment_login()
        app.os.environ["POWERSHOP_EMAIL"] = "other@example.invalid"
        await app.complete_login("001234")
        self.api.verify_otp.assert_not_awaited()

    async def test_failed_mcp_login(self):
        await app.environment_login()
        self.api.verify_otp.side_effect = ValueError("001234")
        for _ in range(2):
            result = await app.complete_login("001234")
            self.assertEqual(result, {"status":"failed_check_server_logs"})
        self.api.verify_otp.assert_awaited_once()
        self.assertNotIn("001234",app.STORE.with_name("pending.json").read_text())

    async def test_failure_diagnostics(self):
        from io import StringIO
        from contextlib import redirect_stderr
        for error, expected in [(app.ProviderHTTPError("email request", 404), "HTTP 404"),
                                (app.ProviderHTTPError("email request", 429), "Rate limited"),
                                (TimeoutError("sensitive"), "Timeout")]:
            self.api.send_otp.side_effect = error
            log = StringIO()
            with redirect_stderr(log):
                await app.environment_login()
            self.assertIn(expected,log.getvalue())
            self.assertNotIn("sensitive",log.getvalue())
            self.assertNotIn("test@example.invalid",log.getvalue())

    async def test_preflight(self):
        with patch("app.tempfile.TemporaryFile", side_effect=PermissionError()):
            await app.environment_login()
        self.api.send_otp.assert_not_awaited()
