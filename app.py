"""Read-only MCP adapter for Powershop NZ."""
import asyncio
import getpass
import hmac
import json
import math
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, UTC
from pathlib import Path
from zoneinfo import ZoneInfo

from mcp.server.fastmcp import FastMCP
import aiohttp
from provider.api import PowershopAPIClient, ProviderHTTPError, _VOUCHERS_QUERY
from provider.secure import Secure

NZ = ZoneInfo("Pacific/Auckland")
STORE = Path(os.getenv("DATA_DIR", "data")) / "session.json"
server = FastMCP("Powershop NZ", stateless_http=True, json_response=True)
lock = asyncio.Lock()
client = None


def save(state, path=None):
    path = path or STORE
    STORE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=STORE.parent, delete=False) as f:
        json.dump(state, f)
    os.replace(f.name, path)


def secure_mode():
    default = "secure" if os.getenv("POWERSHOP_PASSWORD") else "app"
    mode = os.getenv("POWERSHOP_PLATFORM", default).lower().strip()
    if mode not in {"secure","app"}:
        raise ValueError("Use POWERSHOP_PLATFORM=secure or app")
    return mode == "secure"


portal = Secure()
shop_lock = asyncio.Lock()
SHOP_MESSAGE = ("Shop unavailable on the app API in this version. "
                "Use get_owned_packs for redeemable packs, or open Powershop to browse offers.")


def unavailable():
    return {"available": False, "platform": "app", "message": SHOP_MESSAGE}


@server.tool()
async def capabilities() -> dict:
    """Report configured platform and feature availability, independent of login status."""
    legacy = secure_mode()
    return dict(platform="secure" if legacy else "app", shop=legacy,
                shop_notice=None if legacy else SHOP_MESSAGE, billing_summary=True,
                daily_and_hourly_usage=not legacy, owned_packs=not legacy,
                purchase_execution=False, account_holder_checkout=legacy)


@server.tool()
async def get_owned_packs() -> dict:
    """Redeemable packs already bought on the app platform. Not a shop catalogue."""
    if secure_mode():
        return dict(available=False, message="Use Transactions > Powerpacks Purchased in the secure portal.")
    result = await fetch("owned")
    return dict(available=True, more=bool(result["pageInfo"]["hasNextPage"]), packs=[
        dict(name=n["displayName"], available_from=n.get("availableFrom"),
             balance_nzd=int(n["balance"])/100, value_nzd=int(n["voucherValue"])/100)
        for edge in result["edges"] if (n := edge.get("node")) and int(n["balance"])>0])


@server.tool()
async def get_power_coverage() -> dict:
    """Secure portal daily estimates and uncovered cost, distinct from invoice balance."""
    if not secure_mode():
        return dict(available=False, message="Daily dashboard estimates require secure. See get_owned_packs.")
    return dict(available=True, **await portal.read("balance"))


@server.tool()
async def get_shop_offers(min_discount_pct: float = 0) -> dict:
    """Current secure Shop packs ranked by savings percentage. App users receive an availability notice."""
    if not secure_mode():
        return unavailable()
    if not 0 <= min_discount_pct <= 100:
        raise ValueError("Use 0 to 100 percent")
    rows = await portal.read("shop")
    return dict(available=True, checked_at=datetime.now(NZ).isoformat(),
                offers=[r for r in rows if r["discount_pct"] >= min_discount_pct])


@server.tool()
async def check_shop_changes(min_discount_pct: float = 10) -> dict:
    """Poll Secure Shop. Return new or changed qualifying offers since the previous poll at this threshold."""
    if not secure_mode():
        return unavailable()
    async with shop_lock:
        result = await get_shop_offers(min_discount_pct)
        path = STORE.with_name("shop-watch.json")
        previous = json.loads(path.read_text()) if path.exists() else {}
        threshold = str(float(min_discount_pct))
        old = previous.get(threshold, [])
        current = result["offers"]
        changes = [r for r in current if r not in old]
        initial = threshold not in previous
        previous[threshold] = current
        save(previous, path)
        return dict(available=True, initial=initial, checked_at=result["checked_at"],
                    qualifying_count=len(current), new_or_changed=changes)


@server.tool()
async def prepare_purchase(offer_id: str, quantity: int = 1) -> dict:
    """Verify a fresh quote for manual account-holder approval. Never modifies a cart or buys power."""
    if not secure_mode():
        return unavailable()
    if quantity < 1 or not offer_id.isascii() or not offer_id.isdigit():
        raise ValueError("Choose a listed offer ID and positive quantity.")
    item = await portal.read("detail", offer_id)
    if quantity > item["maximum"]:
        raise ValueError("Quantity exceeds the displayed pack limit.")
    return dict(available=True, quote=item, quantity=quantity, checked_at=datetime.now(NZ).isoformat(),
                total_nzd=round(item["price_nzd"]*quantity,2),
                total_saving_nzd=round(item["saving_nzd"]*quantity,2),
                status="Review timing, total and availability in Powershop. Account holder must complete checkout.",
                purchased=False)


def describe_failure(exc):
    """Never log response bodies, URLs, exception messages or request data."""
    if isinstance(exc, ProviderHTTPError):
        hint = {
            404: "Check the account email and app.powershop.nz access. The endpoint may have changed.",
            429: "Rate limited. Wait before retrying.",
            403: "Provider refused the request.",
            401: "Provider rejected authentication.",
        }.get(exc.status, "Check provider availability and client compatibility.")
        return f"{exc.step} HTTP {exc.status}. {hint}"
    if isinstance(exc, PermissionError):
        return "Permission denied. Check the data volume is writable by the container user (UID 10001)."
    if isinstance(exc, aiohttp.ClientConnectorDNSError):
        return "DNS lookup failed. Check container DNS."
    if isinstance(exc, aiohttp.ClientSSLError):
        return "TLS validation failed. Check clock and certificates."
    if isinstance(exc, TimeoutError):
        return "Timeout. Check outbound HTTPS access."
    if isinstance(exc, aiohttp.ClientConnectionError):
        return "Connection failed. Check outbound HTTPS access."
    if isinstance(exc, OSError):
        return f"Operating system error {exc.errno}. Check volume space and permissions."
    if isinstance(exc, json.JSONDecodeError):
        return "Invalid JSON. Check the indicated operation."
    return type(exc).__name__


async def environment_login(submitted_code=None):
    """One login attempt per deployment. Never replace a working session."""
    if secure_mode():
        print("Secure platform selected. Shop login occurs on first request.", file=sys.stderr)
        return
    if STORE.exists():
        return
    email = os.getenv("POWERSHOP_EMAIL", "").strip()
    code = submitted_code if submitted_code is not None else os.getenv("POWERSHOP_OTP", "").strip()
    if not email:
        return
    request = os.getenv("POWERSHOP_REQUEST_ID", "1")
    pending = STORE.with_name("pending.json")
    def report(message):
        print(message, file=sys.stderr, flush=True)

    api = PowershopAPIClient()
    stage = "read pending request"
    try:
        state = json.loads(pending.read_text()) if pending.exists() else {}
        if state.get("email") != email or state.get("request") != request:
            if code:
                report("Clear POWERSHOP_OTP to request a matching email code.")
                return
            stage = "check session storage"
            STORE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=STORE.parent):
                pass
            stage = "request email code"
            journey = await api.send_otp(email)
            stage = "save pending request"
            save(dict(email=email, request=request, journey=journey), pending)
            report("Code requested. Use complete_login through your trusted MCP client.")
            return
        if not code:
            report("Waiting for complete_login. Change POWERSHOP_REQUEST_ID to resend.")
            return
        if state.get("attempted"):
            report("Code already attempted. Clear POWERSHOP_OTP and change POWERSHOP_REQUEST_ID.")
            return
        stage = "record attempt"
        save(dict(state, attempted=True), pending)
        stage = "verify code"
        await api.verify_otp(email, code, state["journey"])
        stage = "load account"
        accounts = (await api.get_account_info())["viewer"]["accounts"]
        choices = [(a["number"], p["id"]) for a in accounts for p in a.get("properties") or []]
        stage = "select property"
        index = int(os.getenv("POWERSHOP_PROPERTY_INDEX") or (1 if len(choices) == 1 else 0))
        if not 1 <= index <= len(choices):
            report("Property selection required. Use interactive login to identify the property.")
            return
        account, prop = choices[index-1]
        stage = "save session"
        save(dict(account=account, property=prop, token=api.refresh_token))
        stage = "remove pending request"
        pending.unlink(missing_ok=True)
        report("Powershop session saved. Remove POWERSHOP_OTP if set.")
    except Exception as exc:
        report(f"Login failed at {stage}: {describe_failure(exc)}")
        if stage in ("verify code", "load account", "save session", "select property"):
            report("For a fresh code run python app.py login in the container console, then restart.")
    finally:
        await api.close()


@server.tool()
async def complete_login(code: str) -> dict[str, str]:
    """Verify the pending Powershop email code once. Only use a trusted private client.
    Pass the code as text to preserve leading zeroes. Never include it in a chat message.
    """
    if secure_mode():
        return {"status":"secure_uses_password"}
    async with lock:
        if STORE.exists():
            return {"status": "already_configured"}
        if not os.getenv("POWERSHOP_EMAIL", "").strip() or not STORE.with_name("pending.json").exists():
            return {"status": "no_pending_request"}
        code = code.strip()
        if not code or len(code) > 64 or not code.isascii() or not code.isalnum():
            return {"status": "invalid_format"}
        await environment_login(submitted_code=code)
        return {"status": "session_saved" if STORE.exists() else "failed_check_server_logs"}


async def login():
    api = PowershopAPIClient()
    try:
        email = input("Powershop NZ email: ").strip()
        journey = await api.send_otp(email)
        await api.verify_otp(email, getpass.getpass("Email code: ").strip(), journey)
        accounts = (await api.get_account_info())["viewer"]["accounts"]
        choices = [(a["number"], p) for a in accounts for p in a.get("properties") or []]
        for i, (number, prop) in enumerate(choices, 1):
            print(i, number, prop.get("address"))
        index = int(input("Property number: ")) if len(choices) > 1 else 1
        if not 1 <= index <= len(choices):
            raise ValueError()
        number, prop = choices[index - 1]
        save(dict(account=number, property=prop["id"], token=api.refresh_token))
        print("Saved. Restart the server after changing accounts.")
    finally:
        await api.close()


async def fetch(*args):
    if secure_mode():
        raise ValueError("Interval usage unavailable on Secure. Use get_power_coverage for estimates.")
    global client
    async with lock:
        if not STORE.exists():
            raise ValueError("Complete Powershop login first. Check local server logs.")
        try:
            state = json.loads(STORE.read_text())
            if client is None:
                client = PowershopAPIClient(state["token"])
            try:
                if args == ("owned",):
                    data = await client._graphql(_VOUCHERS_QUERY, {"accountNumber":state["account"]})
                    return data["vouchersForAccount"]
                if args:
                    return await client.get_measurements(state["account"], state["property"], *args)
                return await client.get_account_data(state["account"])
            finally:
                await client.close()
                if client.refresh_token != state["token"]:
                    save(dict(state, token=client.refresh_token))
        except Exception:
            raise ValueError("Powershop request failed. Check connection and local login.") from None


def summarise(nodes, start, end, hourly=False):
    first = datetime.combine(start, datetime.min.time(), NZ).astimezone(UTC)
    stop = datetime.combine(end + timedelta(days=1), datetime.min.time(), NZ).astimezone(UTC)
    count = int((stop-first).total_seconds()/3600) if hourly else (end-start).days+1
    def key(i):
        if hourly:
            return (first + timedelta(hours=i)).astimezone(NZ).isoformat()
        return (start + timedelta(days=i)).isoformat()
    slots = dict.fromkeys(key(i) for i in range(count))
    quality = {}
    for node in nodes:
        stamp = datetime.fromisoformat(node["startAt"])
        if not stamp.tzinfo:
            raise ValueError("Expected timestamp with timezone")
        local = stamp.astimezone(NZ)
        k = local.isoformat() if hourly else local.date().isoformat()
        if not first <= stamp.astimezone(UTC) < stop:
            continue
        if k not in slots or k in quality or (not hourly and local.time() != datetime.min.time()):
            raise ValueError("Unexpected or duplicate interval")
        if node.get("endAt"):
            expected = key(list(slots).index(k)+1)
            boundary = (datetime.fromisoformat(expected) if hourly else
                        datetime.fromisoformat(expected).replace(tzinfo=NZ))
            finish = datetime.fromisoformat(node["endAt"])
            if not finish.tzinfo or finish.astimezone(UTC) != boundary.astimezone(UTC):
                raise ValueError("Unexpected interval length")
        if node.get("value") is None:
            continue
        value = float(node["value"])
        if not math.isfinite(value) or value < 0:
            raise ValueError("Invalid consumption")
        slots[k] = value
        quality[k] = ((node.get("metaData") or {}).get("utilityFilters") or {}).get("readingQuality")
    missing = [k for k,v in slots.items() if v is None]
    return dict(timezone="Pacific/Auckland", kwh=slots, missing=missing, quality=quality,
                observed_kwh=round(sum(v for v in slots.values() if v is not None), 5))


@server.tool()
async def daily_usage(start: date, end: date) -> dict:
    """Combined kWh for inclusive NZ dates, up to 62 days. Null means unavailable."""
    days = (end-start).days+1
    if not 1 <= days <= 62:
        raise ValueError("Select 1 to 62 days")
    return summarise(await fetch(days, end.isoformat(), "DAY_INTERVAL"), start, end)


@server.tool()
async def hourly_usage(day: date) -> dict:
    """Combined kWh for one NZ day with timezone offsets, including DST changes."""
    return summarise(await fetch(25, day.isoformat(), "HOUR_INTERVAL"), day, day, True)


@server.tool()
async def compare_usage(start: date, end: date, monitor_kwh: float) -> dict:
    """Compare a supplied combined monitor total with Powershop for the same completed days."""
    if end >= datetime.now(NZ).date() or not math.isfinite(monitor_kwh) or monitor_kwh < 0:
        raise ValueError("Use completed days and a nonnegative kWh total")
    data = await daily_usage(start, end)
    if data["missing"]:
        return {"comparison_available": False, "missing": data["missing"]}
    total = data["observed_kwh"]
    diff = monitor_kwh-total
    return dict(comparison_available=True, powershop_kwh=total, monitor_kwh=monitor_kwh,
                monitor_minus_powershop_kwh=round(diff, 5), quality=data["quality"],
                difference_percent=round(100*diff/total, 3) if total else None)


@server.tool()
async def billing_summary() -> dict:
    """Account balance in NZD and billing dates. No names, addresses or account IDs."""
    if secure_mode():
        return await portal.read("billing")
    account = await fetch()
    return dict(balance_nzd=account["balance"]/100 if account.get("balance") is not None else None,
                dates=account.get("billingOptions"))


def configure_hosts(settings):
    """Add exact host:port entries for direct clients without changing Origin policy."""
    for entry in os.getenv("MCP_ALLOWED_HOSTS", "").split(","):
        host = entry.strip()
        if not host:
            continue
        if any(c in host for c in "*/?#@") or any(c.isspace() for c in host):
            raise ValueError("MCP_ALLOWED_HOSTS requires exact host or host:port entries")
        if host not in settings.allowed_hosts:
            settings.allowed_hosts.append(host)


def protected(app, secret):
    if len(secret) < 32 or not secret.isascii():
        raise ValueError("Set a random MCP_TOKEN of at least 32 ASCII characters")
    async def gate(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            if not hmac.compare_digest(
                headers.get(b"authorization", b""), ("Bearer "+secret).encode()
            ):
                from starlette.responses import Response
                return await Response(status_code=401)(scope, receive, send)
        return await app(scope, receive, send)
    return gate


if __name__ == "__main__":
    mode = sys.argv[1:]
    if mode == ["login"] and secure_mode():
        sys.exit("Secure uses POWERSHOP_EMAIL and POWERSHOP_PASSWORD. No OTP required.")
    if mode == ["login"]:
        try:
            asyncio.run(login())
        except Exception as exc:
            sys.exit("Login failed: " + describe_failure(exc))
    elif mode == ["http"]:
        import uvicorn
        configure_hosts(server.settings.transport_security)
        gateway = protected(server.streamable_http_app(), os.getenv("MCP_TOKEN",""))
        asyncio.run(environment_login())
        uvicorn.run(gateway,
                    host="0.0.0.0", port=8000, access_log=False)
    elif not mode:
        asyncio.run(environment_login())
        server.run()
    else:
        sys.exit("Usage: python app.py [login|http]")
