import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock
from lxml import html
import app
from provider.secure import login_form, coverage, Secure, PortalError, offer_rows

LOGIN = """<form method="post" action="/signin"><input type="hidden" name="csrf" value="dummy">
<input type="text" name="customer[email]"><input type="password" name="customer[password]"></form>"""
SHOP = """<h2>Special Packs</h2><ul><li title="Test"><a href="/customers/1/shop/42"></a>
25% off <span>$15.00</span> Get $20.00 power about $5.00 per day</li></ul>
<h2>Top Up Packs</h2><ul><li><a href="/customers/1/shop/43">Standard Power</a></li></ul>"""
DETAIL = "Test $15.00 Get $20.00 worth of power. Maximum of 2 packs"

class SecureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for ctx in [patch.dict(os.environ,dict(POWERSHOP_PASSWORD='fake',POWERSHOP_EMAIL='test@example.invalid'),clear=True),
                    patch.object(app,"STORE",Path(self.tmp.name)/"session.json"),
                    patch.object(app,"portal",Secure())]:
            ctx.start()
            self.addCleanup(ctx.stop)
        app.portal.connect = AsyncMock()
        app.portal.page = AsyncMock()

    def test_login_origin(self):
        _, data = login_form(html.fromstring(LOGIN),"a","b")
        self.assertEqual(data["csrf"],"dummy")
        self.assertEqual(data["customer[password]"],"b")
        with self.assertRaises(PortalError):
            login_form(html.fromstring(LOGIN.replace('/signin','https://example.org/')),"a","b")

    def test_usage(self):
        doc = html.fromstring("<div>currently using about 10 kWh per day Uncontrolled 6 kWh Controlled 4 kWh</div>")
        self.assertEqual(coverage(doc)["controlled_kwh_per_day"],4)

    def test_empty_shop(self):
        with self.assertRaises(PortalError):
            offer_rows(html.fromstring(LOGIN))

    async def test_app_notice(self):
        os.environ.clear()
        for result in [await app.get_shop_offers(),await app.check_shop_changes(),await app.prepare_purchase("42")]:
            self.assertFalse(result["available"])
            self.assertIn("Shop unavailable",result["message"])
            self.assertNotIn("offers",result)
        app.portal.connect.assert_not_awaited()

    async def test_ownership(self):
        os.environ.clear()
        with patch.object(app,"fetch",AsyncMock(return_value=dict(pageInfo={"hasNextPage":False},
                edges=[dict(node=dict(displayName="Credit",balance=325,voucherValue=1000))]))):
            self.assertEqual((await app.get_owned_packs())["packs"][0]["balance_nzd"],3.25)

    async def test_changes(self):
        app.portal.customer="/customers/1"
        app.portal.page.return_value=html.fromstring(SHOP)
        self.assertEqual((await app.check_shop_changes())["new_or_changed"][0]["discount_pct"],25)
        self.assertEqual((await app.check_shop_changes())["new_or_changed"],[])
        app.portal.page.return_value=html.fromstring(SHOP.replace("15.00","14.00"))
        self.assertEqual((await app.check_shop_changes())["new_or_changed"][0]["saving_nzd"],6)

    async def test_quote(self):
        app.portal.customer="/customers/1"
        app.portal.page.side_effect=[html.fromstring(SHOP),html.fromstring(DETAIL)]*2
        result = await app.prepare_purchase("42",2)
        self.assertFalse(result["purchased"])
        self.assertEqual(result["total_nzd"],30)
        with self.assertRaises(ValueError):
            await app.prepare_purchase("42",3)
        self.assertTrue(all(len(c.args)==1 for c in app.portal.page.await_args_list))

    async def test_changed_price(self):
        app.portal.customer="/customers/1"
        app.portal.page.side_effect=[html.fromstring(SHOP),html.fromstring(DETAIL.replace("15.00","16.00"))]
        with self.assertRaises(PortalError):
            await app.prepare_purchase("42")

    async def test_no_otp(self):
        with patch.object(app,"PowershopAPIClient") as client:
            await app.environment_login()
            client.assert_not_called()

    async def test_landing_route(self):
        from provider.secure import ROOT
        doc = html.fromstring("<p>Welcome</p>",base_url=ROOT+"customers/123/usage")
        self.assertEqual(await app.portal.resolve_customer(doc),"/customers/123")

    async def test_account_overview(self):
        doc = html.fromstring('<div><a href="/customer/logout">Logout</a><a href="/usage">Usage</a></div>')
        app.portal.page.return_value=html.fromstring('<a href="/customers/123/statement/account_reviews">Bills</a>')
        self.assertEqual(await app.portal.resolve_customer(doc),"/customers/123")
        app.portal.page.assert_awaited_once_with("/usage")

    async def test_login_diagnostics(self):
        for markup, reason in [(LOGIN,"sign-in form"),('<input autocomplete="one-time-code">',"additional verification"),
                ('<a href="https://example.org/customers/1/shop">Shop</a>',"Unrecognised"),
                ('<a href="/customer/logout">Logout</a>',"property selection"),
                ('<div><a href="/customers/1/shop"></a><a href="/customers/2/usage"></a></div>',"Multiple")]:
            with self.assertRaisesRegex(PortalError,reason):
                await app.portal.resolve_customer(html.fromstring(markup))
        app.portal.page.assert_not_awaited()

    def test_submit_value(self):
        form=LOGIN.replace("</form>",'<input type="submit" name="commit" value="Login"></form>')
        self.assertEqual(login_form(html.fromstring(form),"a","b")[1]["commit"],"Login")

    async def test_secure_sign_in_to_shop(self):
        from provider.secure import ROOT
        portal = Secure()
        portal.page = AsyncMock(side_effect=[
            html.fromstring(LOGIN,base_url=ROOT),
            html.fromstring('<a href="/customers/1/usage?period=1">Usage</a>'),
            html.fromstring(SHOP)])
        try:
            self.assertEqual((await portal.read("shop"))[0]["offer_id"], "42")
            self.assertEqual(portal.page.await_args_list[-1].args,("/customers/1/shop",))
        finally:
            await portal.session.close()

    async def test_signed_in_password_field(self):
        doc = html.fromstring('<div><a href="/customer/logout">Logout</a><input type="password"><a href="/customers/1/shop">Shop</a></div>')
        self.assertEqual(await app.portal.resolve_customer(doc),"/customers/1")

    async def test_cooldown_preserves_safe_reason(self):
        portal = Secure()
        portal.page = AsyncMock(side_effect=[html.fromstring(LOGIN),
            html.fromstring('<div>Incorrect email or password: private@example.invalid'+LOGIN+'</div>')])
        for reason in ("invalid login details","Login paused"):
            with self.assertRaisesRegex(PortalError,reason) as err:
                await portal.read("shop")
            self.assertIn("invalid login details",str(err.exception))
            self.assertNotIn("private@",str(err.exception))
        self.assertEqual(portal.page.await_count,2)
