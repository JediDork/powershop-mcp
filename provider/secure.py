"""Legacy NZ web portal. Only the portal's own login form may receive a POST."""
import asyncio
import os
import re
from decimal import Decimal, ROUND_HALF_UP
from time import monotonic
from urllib.parse import urljoin, urlsplit

import aiohttp
from lxml import html

ROOT = "https://secure.powershop.co.nz/"
SHOP = re.compile(r"/customers/[0-9]+/shop/([0-9]+)/?")
MONEY = r"\$([\d,]+\.\d{2})"


class PortalError(ValueError):
    pass


def local(url):
    full = urljoin(ROOT, url)
    parts = urlsplit(full)
    if parts.scheme != "https" or parts.netloc != "secure.powershop.co.nz" or "\\" in full:
        raise PortalError("Unexpected portal destination. Request stopped.")
    return full


def plain(node):
    return " ".join(" ".join(node.xpath(".//text()[not(ancestor::script or ancestor::style)]")).split())


def login_form(doc, email, password):
    forms = doc.xpath('//form[.//input[@type="password"]]')
    if len(forms) != 1 or forms[0].method.upper() != "POST":
        raise PortalError("No supported email/password login form. Check the platform.")
    form = forms[0]
    inputs = form.xpath('.//input[@name]')
    emails = [i for i in inputs if i.type in ("email", "text") and
              (i.type == "email" or re.search("mail|login|username", i.name, re.I))]
    passwords = [i for i in inputs if i.type == "password"]
    if len(emails) != 1 or len(passwords) != 1:
        raise PortalError("Unsupported login fields.")
    fields = dict(form.form_values())
    fields[emails[0].name] = email
    fields[passwords[0].name] = password
    submit = form.xpath('.//input[@type="submit" and @name] | .//button[@type="submit" and @name]')
    if len(submit) == 1:
        fields[submit[0].get("name")] = submit[0].get("value", "")
    return local(form.action or doc.base_url or ROOT), fields


def portal_path(doc, href):
    """Read account links only on the NZ portal, including relative navigation."""
    try:
        return urlsplit(local(urljoin(doc.base_url or ROOT, href))).path
    except (PortalError, ValueError):
        return ""


def account_ids(doc):
    # A landing page may itself be the only account-specific link.
    ids = set()
    for href in [doc.base_url or ROOT, *doc.xpath("//a/@href")]:
        match = re.match(r"^/customers/([0-9]+)(?:/|$)", portal_path(doc, href))
        if match:
            ids.add(match[1])
    return ids


def check_sign_in(doc):
    text = plain(doc)
    paths = {portal_path(doc, h) for h in doc.xpath("//a/@href")}
    if doc.xpath('//input[@autocomplete="one-time-code"]') or re.search(
        r"enter (?:your |the )?(?:verification|security) code", text, re.I
    ):
        raise PortalError("Powershop requires additional verification. Check the portal in your browser.")
    if doc.xpath('//input[@type="password"]') and "/customer/logout" not in paths:
        # Classify locally. Never expose the returned HTML or provider messages.
        hints = (
            (r"account (?:is |has been )?locked|too many (?:failed |login )?attempts",
             "Powershop reports a login lock or attempt limit. Stop retries and check the portal."),
            (r"incorrect (?:email|password)|invalid (?:email|password|login|credentials)|(?:email|password)[^.]{0,45}(?:incorrect|invalid|not recognised|not recognized|did not match)",
             "Powershop reports invalid login details. Check the Secure credentials locally."),
            (r"cookies? (?:are |is )?(?:blocked|disabled)|session (?:has )?expired|invalid authenticity token",
             "Powershop reports a cookie or session problem during login."),
            (r"verify (?:that )?you are human|complete the captcha",
             "Powershop requires browser verification. Check the portal manually."),
        )
        for pattern, message in hints:
            if re.search(pattern, text, re.I):
                raise PortalError(message)
        raise PortalError("Powershop returned the sign-in form without a recognised reason. Check credentials locally and confirm browser login.")
    if len(account_ids(doc)) > 1:
        raise PortalError("Multiple customer accounts found. No account selected.")


def cents(value):
    return int(Decimal(value.replace(",", ""))*100)


def offer_rows(doc):
    found = {}
    for link in doc.xpath('//a[@href]'):
        match = SHOP.fullmatch(urlsplit(link.get("href")).path)
        if not match:
            continue
        local(link.get("href"))
        key = match[1]
        li = link.xpath("ancestor::li[1]")
        if not li:
            continue
        text = plain(li[0])
        heading = link.xpath("preceding::h2[1]")
        section = plain(heading[0]) if heading else ""
        name = plain(link) or link.get("title") or li[0].get("title") or link.get("aria-label")
        if not name:
            name = " ".join(link.xpath(".//img/@alt"))
        if "top up" in section.lower() or name == "Standard Power":
            continue
        amounts = re.search(MONEY + r".*?\bGet\s*" + MONEY, text, re.I)
        if not amounts or not name:
            raise PortalError("Unrecognised pack layout. Check the Shop in Powershop.")
        cost, value = map(cents, amounts.groups())
        if not 0 < cost <= value:
            raise PortalError("Unexpected pack amounts.")
        saving = value-cost
        found[key] = dict(offer_id=key, name=name[:100], category=section[:80],
                          price_nzd=cost/100, power_value_nzd=value/100,
                          saving_nzd=saving/100, discount_pct=float(
                              (Decimal(100)*saving/value).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)))
    if not found:
        raise PortalError("No verifiable offers. Check sign-in or Shop layout.")
    return sorted(found.values(), key=lambda x: -x["discount_pct"])


def coverage(doc):
    text = plain(doc)
    def number(pattern):
        m = re.search(pattern, text, re.I)
        if m:
            return float(m[1].replace(",", ""))
    total = number(r"currently using about\s+([\d.]+)\s*kWh")
    if total is None:
        raise PortalError("Daily usage estimate unavailable.")
    return dict(estimated=True, kwh_per_day=total,
                controlled_kwh_per_day=number(r"\bControlled\s+([\d.]+)\s*kWh"),
                uncontrolled_kwh_per_day=number(r"\bUncontrolled\s+([\d.]+)\s*kWh"),
                nzd_per_day=number(MONEY+r"\s*per day"),
                uncovered_nzd=number(MONEY+r"\s*\([^)]*\)\s*more than you have bought"))


class Secure:
    def __init__(self):
        self.session = None
        self.guard = asyncio.Lock()
        self.retry_after = 0
        self.customer = None
        self.last_failure = None

    async def page(self, url, form=None):
        for _ in range(6):
            async with self.session.request("POST" if form else "GET", local(url),
                                            data=form, allow_redirects=False,
                                            headers={"Origin": ROOT.rstrip("/"), "Referer": ROOT} if form else {}) as response:
                if response.status in (301, 302, 303):
                    url = local(urljoin(str(response.url), response.headers["Location"]))
                    form = None
                    continue
                if response.status != 200:
                    raise PortalError(f"Powershop portal HTTP {response.status}")
                return html.fromstring(await response.text(), base_url=str(response.url))
        raise PortalError("Too many redirects.")

    async def connect(self):
        if self.session and not self.session.closed:
            return
        remaining = self.retry_after - monotonic()
        if remaining > 0:
            raise PortalError(f"Login paused for {int(remaining)+1}s. {self.last_failure}")
        try:
            await self.sign_in()
        except Exception as exc:
            self.retry_after = monotonic()+300
            self.last_failure = str(exc) if isinstance(exc, PortalError) else "Portal connection or response error."
            if self.session and not self.session.closed:
                await self.session.close()
            raise PortalError(self.last_failure) from None
        self.last_failure = None
        self.retry_after = 0

    async def sign_in(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25))
        email = os.environ.get("POWERSHOP_EMAIL","").strip()
        password = os.environ.get("POWERSHOP_PASSWORD","")
        if not email or not password:
            raise PortalError("Configure POWERSHOP_EMAIL and POWERSHOP_PASSWORD locally.")
        doc = await self.page(*login_form(await self.page(ROOT), email, password))
        self.customer = await self.resolve_customer(doc)

    async def resolve_customer(self, doc):
        check_sign_in(doc)
        customers = account_ids(doc)
        if not customers:
            # Only follow a known read-only report after a signed-in landing page.
            paths = {portal_path(doc, href) for href in doc.xpath("//a/@href")}
            if "/customer/logout" in paths:
                report = next((p for p in ("/usage", "/reports/meter_readings", "/properties")
                               if p in paths), None)
                if report:
                    doc = await self.page(report)
                    check_sign_in(doc)
                    customers = account_ids(doc)
            if not customers:
                if "/customer/logout" in paths:
                    raise PortalError("Signed-in navigation found but no customer link. Check property selection in Powershop.")
                raise PortalError("Unrecognised login response. No customer links or logout link. Check for a portal notice or extra sign-in step.")
        return "/customers/" + customers.pop()

    async def read(self, report, offer_id=None):
        async with self.guard:
            try:
                await self.connect()
                if report == "balance":
                    return coverage(await self.page(self.customer+"/balance"))
                if report == "billing":
                    text = plain(await self.page(self.customer+"/statement"))
                    m = re.search(r"Current account balance:\s*(-?)"+MONEY, text, re.I)
                    if not m:
                        raise PortalError("Account balance unavailable.")
                    return dict(balance_nzd=float(m[1]+m[2].replace(",","")), dates=None)
                shop = self.customer+"/shop"
                doc = await self.page(shop)
                rows = offer_rows(doc)
                if report == "shop":
                    return rows
                item = next((row for row in rows if row["offer_id"] == offer_id), None)
                if not item:
                    raise PortalError("Offer unavailable. Refresh the shop.")
                url = local(shop+"/"+item["offer_id"])
                detail = plain(await self.page(url))
                prices = re.search(MONEY+r"\s*Get\s*"+MONEY,detail,re.I)
                limit = re.search(r"Maximum of\s+(\d+)\s+packs?",detail,re.I)
                if (not prices or not limit or item["name"] not in detail or
                    [cents(p)/100 for p in prices.groups()] != [item["price_nzd"],item["power_value_nzd"]]):
                    raise PortalError("Could not confirm offer terms. Review in Powershop.")
                return dict(**item, maximum=int(limit[1]), review_url=url)
            except Exception as exc:
                if self.session and not self.session.closed:
                    await self.session.close()
                if isinstance(exc, PortalError):
                    raise
                raise PortalError("Portal request failed. Check connectivity and login.") from None
