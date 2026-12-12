# Powershop MCP · New Zealand

Unofficial, self-hosted, read-only Model Context Protocol server for accounts on
[secure.powershop.co.nz](https://secure.powershop.co.nz) or [app.powershop.nz](https://app.powershop.nz). No Home Assistant installation required.
Experimental. A live Secure account test confirmed sign-in, Shop listings, power
coverage, billing summary and a purchase quote. No order was placed. App login
and scheduled monitoring were outside the scope of that test.
The private web API may change. This project is independent of Powershop.

## One server, two platforms

**Shop unavailable on the app API in this version.** The app API integration exposes
redeemable packs you already own. These are different from offers for sale.
Shop tools remain visible and return `available: false` with an explanation on App.
Never interpret that response or a login failure as an empty shop.

| Tool | Secure (email and password) | App (email code) |
|---|---|---|
| capabilities | Feature list | Feature list |
| billing_summary | Invoice balance | Balance and billing dates |
| get_shop_offers | Current listed packs ranked by percentage saved | Unavailable |
| check_shop_changes | New and changed qualifying offers | Unavailable |
| prepare_purchase | Price-checked link for manual review | Unavailable |
| get_power_coverage | Estimated daily usage, cost and uncovered amount when shown | Unavailable |
| get_owned_packs | Use the portal's purchase history | First 100 redeemable packs, with more flag |
| complete_login | Unnecessary | Verify email code |
| daily_usage, hourly_usage, compare_usage | Unavailable | Combined usage and comparison |

### Shop monitoring and approval

Call `get_shop_offers` for the current listing. The discount is savings divided by
face value. Future packs can have restrictions on when the credit becomes usable.
Estimates are not a running debt or an invoice. Only the default Shop listing is read.

To monitor changes, have a trusted scheduler call `check_shop_changes` periodically
(e.g. once per day). Notify only when `new_or_changed` contains offers. The first
successful poll returns all qualifying packs. Subsequent polls compare with the last
successful poll at the same min_discount_pct (default 10). Polling state is shared
across clients on the same volume. No built-in schedule or message delivery.

For manual checkout call `prepare_purchase` with the offer_id and quantity.
It reloads the listing and checks the detail page price, value and quantity limit.
It returns a non-binding quote and a private review URL. Only the account holder
should open the link and check the terms, price, eligibility, cart and payment in
Powershop. No tool adds packs, accepts payment details or executes purchases.
No response from a chat client is treated as purchase authorisation.

### App interval reports

Use YYYY-MM-DD dates. For example, ask for hourly usage on 2025-03-02.
For comparison, supply your monitor's full kWh total over the same dates and property.
A negative difference means the monitor recorded less. The server does not call
your monitor directly. Missing intervals are null and block comparison.
Quality flags are passed through when supplied. Estimates and incomplete meter
updates can still affect totals. Check against a bill before drawing conclusions.
The query combines consumption. No controlled/uncontrolled breakdown, tariff estimates,
purchases or account changes are provided.

## Portainer and Docker Compose

[Portainer stack](compose.portainer.yaml) uses the published image.
[Local Compose](compose.yaml) builds from source. Use one stack per property.
The container runs as UID 10001, listens on 8000 and stores watch state and App sessions in /data.
Port 8020 is published on all host interfaces. Restrict access with a firewall.
Use localhost or HTTPS through a trusted proxy. Never expose port 8020 directly to the internet.
On upgrades keep your existing stack name and volume mapping, including session:/data
if you used the local Compose file. Never run two instances against one volume.

### Example stack

Paste this into Portainer's stack editor. Supply variables under Environment variables.
Do not paste your actual credentials into the YAML or commit them to Git.

```yaml
services:
  powershop-mcp:
    image: ghcr.io/jedidork/powershop-mcp:latest
    ports:
      - "8020:8000"
    environment:
      MCP_TOKEN: ${MCP_TOKEN}
      POWERSHOP_EMAIL: ${POWERSHOP_EMAIL}
      POWERSHOP_PASSWORD: "${POWERSHOP_PASSWORD:-}"
    volumes:
      - powershop-data:/data
volumes:
  powershop-data:
```

Connecting from a different machine? See [Postman and LAN access](#postman-and-lan-access) before deploying.

### Where do I get the login credentials?

**Secure:** Set POWERSHOP_EMAIL and POWERSHOP_PASSWORD to the credentials you use
at secure.powershop.co.nz. Set MCP_TOKEN as below. A nonempty password selects
Secure automatically. Redeploy with the updated Compose mapping. Verify with
`capabilities` then `get_shop_offers`. No email code or console login is needed.
Login is attempted on the first data request. Cookies stay in process memory.
This experimental adapter requires one unambiguous account, server-rendered HTML
and a normal sign-in form. Extra sign-in challenges and account selection are
unsupported. If login fails, verify it in the portal. Failed login attempts have
a five-minute cooldown. Do not send your password in chat or commit it to Git.
Docker administrators can inspect environment variables. Use a private host.

**App:** Leave POWERSHOP_PASSWORD empty. You need access to the email inbox for
your app.powershop.nz account. Use the one-time code instructions below.
For custom deployments POWERSHOP_PLATFORM=app or secure overrides automatic
selection. Use a separate volume for each account.

* **POWERSHOP_EMAIL** is the email address you use to sign in to Powershop.
* **The one-time code** comes from Powershop by email after the first deployment.
  Use the code requested by this container, not a separate web or app login.
  Check spam and the container logs if it does not arrive. Keep this code private.
* **MCP_TOKEN** is a separate secret you create yourself. It lets your MCP client
  access the server. Powershop does not supply it. Generate it once using one
  command below, then copy only the resulting 64 characters into Portainer.
  Store the same value in your client's secure bearer token field. In Portainer
  enter the value alone without quotes or the word Bearer.
* The server obtains and renews its own Powershop refresh token after successful
  verification. Leave it in the persistent volume. You never need to copy it.

**Windows PowerShell** (including Windows PowerShell 5.1)

```powershell
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
```

**Linux, macOS or NAS shell with OpenSSL**

```sh
openssl rand -hex 32
```

### App only — sign in once, without redeploying

1. Set **MCP_TOKEN** and **POWERSHOP_EMAIL** in Portainer and deploy. Powershop emails
   a code when there is no saved session or pending request.
2. In the running container's interactive console run `python submit_code.py`.
   Enter the code at the hidden prompt. This calls the server's **complete_login**
   tool over local MCP using the existing bearer token.
   Alternatively use a trusted private MCP tool form with the code as a string.
   Avoid chat messages and clients that store tool inputs.
3. Look for `session_saved`, then call **billing_summary**. The server stores the
   refresh token and selected account/property in /data, never the code. It refuses
   further codes while configured. Keep the volume when updating the container.

**Recovery.** Each pending request allows one verification attempt. For an expired
or rejected code run `python app.py login` in the container console to request a fresh
code and select the property, then restart the container. Use this method for multiple
properties or to replace an expired session. The optional environment settings
POWERSHOP_OTP, POWERSHOP_REQUEST_ID and POWERSHOP_PROPERTY_INDEX remain supported
for customised deployments. They are omitted from the example.

### App only — local build and interactive login

Use a trusted machine with Docker Compose v2 and an interactive terminal.

```sh
git clone https://github.com/JediDork/powershop-mcp.git
cd powershop-mcp
umask 077
echo "MCP_TOKEN=$(openssl rand -hex 32)" > .env
docker compose build
docker compose run --rm powershop login
docker compose up -d
```

Enter your email and one-time code locally. Select the property if prompted.
For Portainer, deploy from the repository with MCP_TOKEN set in stack variables.
If using the Portainer stack console instead, run **python app.py login** inside the running
container and restart it. Keep the same named volume across upgrades.
The workflow attempts to publish linux/amd64 images to GHCR on main after tests.
Registry visibility is independent of repository visibility. Building locally works
without registry access.

## Postman and LAN access

These steps apply to both Secure and App accounts. For a client on the Docker host
use `http://127.0.0.1:8020/mcp`. Loopback works with the example stack as written.

For a client on another machine, add this optional line inside the service's
existing `environment` section in either Compose file or the Portainer stack editor.

```yaml
      MCP_ALLOWED_HOSTS: "192.0.2.10:8020"
```

Replace the example address with the Docker host's IP or DNS name and the published
port used by your client. Omit the scheme and path. Separate multiple entries with
commas. This checks the destination Host header, not the client's source IP.
Adding a Portainer variable alone does not pass it into the container unless the
stack references it. Pull the updated image and recreate the container with the same volume.

| MCP connection setting | Value |
|---|---|
| Transport | Streamable HTTP |
| Example LAN URL | `http://192.0.2.10:8020/mcp` |
| Bearer token | Value of MCP_TOKEN |
| Host | Let the client derive it from the URL |
| Origin | Leave unset. Empty is also accepted. The SDK validates supplied origins. |

Use plain HTTP only on a trusted private network. Use HTTPS for remote access.
Connect, list tools and run `capabilities` to check the selected platform.
Run `billing_summary` to verify Powershop access separately.

| Response | What to check |
|---|---|
| 401 | Check the bearer token against MCP_TOKEN. |
| 403 | Check whether a client or proxy supplied an untrusted Origin. |
| 421 | Match the Host header, including port, to MCP_ALLOWED_HOSTS. |
| Tools list works but billing fails | Check Powershop login, platform and container logs. |

### Passwords containing a dollar sign in Compose

When typing a password **directly into Compose YAML**, escape each literal
`# Powershop MCP · New Zealand

Unofficial, self-hosted, read-only Model Context Protocol server for accounts on
[secure.powershop.co.nz](https://secure.powershop.co.nz) or [app.powershop.nz](https://app.powershop.nz). No Home Assistant installation required.
Experimental. A live Secure account test confirmed sign-in, Shop listings, power
coverage, billing summary and a purchase quote. No order was placed. App login
and scheduled monitoring were outside the scope of that test.
The private web API may change. This project is independent of Powershop.

## One server, two platforms

**Shop unavailable on the app API in this version.** The app API integration exposes
redeemable packs you already own. These are different from offers for sale.
Shop tools remain visible and return `available: false` with an explanation on App.
Never interpret that response or a login failure as an empty shop.

| Tool | Secure (email and password) | App (email code) |
|---|---|---|
| capabilities | Feature list | Feature list |
| billing_summary | Invoice balance | Balance and billing dates |
| get_shop_offers | Current listed packs ranked by percentage saved | Unavailable |
| check_shop_changes | New and changed qualifying offers | Unavailable |
| prepare_purchase | Price-checked link for manual review | Unavailable |
| get_power_coverage | Estimated daily usage, cost and uncovered amount when shown | Unavailable |
| get_owned_packs | Use the portal's purchase history | First 100 redeemable packs, with more flag |
| complete_login | Unnecessary | Verify email code |
| daily_usage, hourly_usage, compare_usage | Unavailable | Combined usage and comparison |

### Shop monitoring and approval

Call `get_shop_offers` for the current listing. The discount is savings divided by
face value. Future packs can have restrictions on when the credit becomes usable.
Estimates are not a running debt or an invoice. Only the default Shop listing is read.

To monitor changes, have a trusted scheduler call `check_shop_changes` periodically
(e.g. once per day). Notify only when `new_or_changed` contains offers. The first
successful poll returns all qualifying packs. Subsequent polls compare with the last
successful poll at the same min_discount_pct (default 10). Polling state is shared
across clients on the same volume. No built-in schedule or message delivery.

For manual checkout call `prepare_purchase` with the offer_id and quantity.
It reloads the listing and checks the detail page price, value and quantity limit.
It returns a non-binding quote and a private review URL. Only the account holder
should open the link and check the terms, price, eligibility, cart and payment in
Powershop. No tool adds packs, accepts payment details or executes purchases.
No response from a chat client is treated as purchase authorisation.

### App interval reports

Use YYYY-MM-DD dates. For example, ask for hourly usage on 2025-03-02.
For comparison, supply your monitor's full kWh total over the same dates and property.
A negative difference means the monitor recorded less. The server does not call
your monitor directly. Missing intervals are null and block comparison.
Quality flags are passed through when supplied. Estimates and incomplete meter
updates can still affect totals. Check against a bill before drawing conclusions.
The query combines consumption. No controlled/uncontrolled breakdown, tariff estimates,
purchases or account changes are provided.

## Portainer and Docker Compose

[Portainer stack](compose.portainer.yaml) uses the published image.
[Local Compose](compose.yaml) builds from source. Use one stack per property.
The container runs as UID 10001, listens on 8000 and stores watch state and App sessions in /data.
Port 8020 is published on all host interfaces. Restrict access with a firewall.
Use localhost or HTTPS through a trusted proxy. Never expose port 8020 directly to the internet.
On upgrades keep your existing stack name and volume mapping, including session:/data
if you used the local Compose file. Never run two instances against one volume.

### Example stack

Paste this into Portainer's stack editor. Supply variables under Environment variables.
Do not paste your actual credentials into the YAML or commit them to Git.

```yaml
services:
  powershop-mcp:
    image: ghcr.io/jedidork/powershop-mcp:latest
    ports:
      - "8020:8000"
    environment:
      MCP_TOKEN: ${MCP_TOKEN}
      POWERSHOP_EMAIL: ${POWERSHOP_EMAIL}
      POWERSHOP_PASSWORD: "${POWERSHOP_PASSWORD:-}"
    volumes:
      - powershop-data:/data
volumes:
  powershop-data:
```

Connecting from a different machine? See [Postman and LAN access](#postman-and-lan-access) before deploying.

### Where do I get the login credentials?

**Secure:** Set POWERSHOP_EMAIL and POWERSHOP_PASSWORD to the credentials you use
at secure.powershop.co.nz. Set MCP_TOKEN as below. A nonempty password selects
Secure automatically. Redeploy with the updated Compose mapping. Verify with
`capabilities` then `get_shop_offers`. No email code or console login is needed.
Login is attempted on the first data request. Cookies stay in process memory.
This experimental adapter requires one unambiguous account, server-rendered HTML
and a normal sign-in form. Extra sign-in challenges and account selection are
unsupported. If login fails, verify it in the portal. Failed login attempts have
a five-minute cooldown. Do not send your password in chat or commit it to Git.
Docker administrators can inspect environment variables. Use a private host.

**App:** Leave POWERSHOP_PASSWORD empty. You need access to the email inbox for
your app.powershop.nz account. Use the one-time code instructions below.
For custom deployments POWERSHOP_PLATFORM=app or secure overrides automatic
selection. Use a separate volume for each account.

* **POWERSHOP_EMAIL** is the email address you use to sign in to Powershop.
* **The one-time code** comes from Powershop by email after the first deployment.
  Use the code requested by this container, not a separate web or app login.
  Check spam and the container logs if it does not arrive. Keep this code private.
* **MCP_TOKEN** is a separate secret you create yourself. It lets your MCP client
  access the server. Powershop does not supply it. Generate it once using one
  command below, then copy only the resulting 64 characters into Portainer.
  Store the same value in your client's secure bearer token field. In Portainer
  enter the value alone without quotes or the word Bearer.
* The server obtains and renews its own Powershop refresh token after successful
  verification. Leave it in the persistent volume. You never need to copy it.

**Windows PowerShell** (including Windows PowerShell 5.1)

```powershell
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
```

**Linux, macOS or NAS shell with OpenSSL**

```sh
openssl rand -hex 32
```

### App only — sign in once, without redeploying

1. Set **MCP_TOKEN** and **POWERSHOP_EMAIL** in Portainer and deploy. Powershop emails
   a code when there is no saved session or pending request.
2. In the running container's interactive console run `python submit_code.py`.
   Enter the code at the hidden prompt. This calls the server's **complete_login**
   tool over local MCP using the existing bearer token.
   Alternatively use a trusted private MCP tool form with the code as a string.
   Avoid chat messages and clients that store tool inputs.
3. Look for `session_saved`, then call **billing_summary**. The server stores the
   refresh token and selected account/property in /data, never the code. It refuses
   further codes while configured. Keep the volume when updating the container.

**Recovery.** Each pending request allows one verification attempt. For an expired
or rejected code run `python app.py login` in the container console to request a fresh
code and select the property, then restart the container. Use this method for multiple
properties or to replace an expired session. The optional environment settings
POWERSHOP_OTP, POWERSHOP_REQUEST_ID and POWERSHOP_PROPERTY_INDEX remain supported
for customised deployments. They are omitted from the example.

### App only — local build and interactive login

Use a trusted machine with Docker Compose v2 and an interactive terminal.

```sh
git clone https://github.com/JediDork/powershop-mcp.git
cd powershop-mcp
umask 077
echo "MCP_TOKEN=$(openssl rand -hex 32)" > .env
docker compose build
docker compose run --rm powershop login
docker compose up -d
```

Enter your email and one-time code locally. Select the property if prompted.
For Portainer, deploy from the repository with MCP_TOKEN set in stack variables.
If using the Portainer stack console instead, run **python app.py login** inside the running
container and restart it. Keep the same named volume across upgrades.
The workflow attempts to publish linux/amd64 images to GHCR on main after tests.
Registry visibility is independent of repository visibility. Building locally works
without registry access.

## Postman and LAN access

These steps apply to both Secure and App accounts. For a client on the Docker host
use `http://127.0.0.1:8020/mcp`. Loopback works with the example stack as written.

For a client on another machine, add this optional line inside the service's
existing `environment` section in either Compose file or the Portainer stack editor.

```yaml
      MCP_ALLOWED_HOSTS: "192.0.2.10:8020"
```

Replace the example address with the Docker host's IP or DNS name and the published
port used by your client. Omit the scheme and path. Separate multiple entries with
commas. This checks the destination Host header, not the client's source IP.
Adding a Portainer variable alone does not pass it into the container unless the
stack references it. Pull the updated image and recreate the container with the same volume.

| MCP connection setting | Value |
|---|---|
| Transport | Streamable HTTP |
| Example LAN URL | `http://192.0.2.10:8020/mcp` |
| Bearer token | Value of MCP_TOKEN |
| Host | Let the client derive it from the URL |
| Origin | Leave unset. Empty is also accepted. The SDK validates supplied origins. |

Use plain HTTP only on a trusted private network. Use HTTPS for remote access.
Connect, list tools and run `capabilities` to check the selected platform.
Run `billing_summary` to verify Powershop access separately.

| Response | What to check |
|---|---|
| 401 | Check the bearer token against MCP_TOKEN. |
| 403 | Check whether a client or proxy supplied an untrusted Origin. |
| 421 | Match the Host header, including port, to MCP_ALLOWED_HOSTS. |
| Tools list works but billing fails | Check Powershop login, platform and container logs. |

 as `$`. Double quotes alone do not prevent interpolation. For example,
the fictional password `Demo$Value&7` becomes:

```yaml
      POWERSHOP_PASSWORD: "Demo$$Value&7"
```

The ampersand stays unchanged. This example applies only to an inline YAML
value. Prefer the variable reference in the example stack and keep real
passwords out of source control. When using Portainer's separate variable
field, start with the original password without surrounding quotes.
Recreate the container and run `python -m provider.check_config` with the
original password to check the result before attempting login.

### Secure sign-in troubleshooting

If Postman returns a tool error, the request reached MCP. A successful
`capabilities` call confirms the configured mode only. Run `get_shop_offers`
with `{}` to test a signed-in request.

| Secure response | Next step |
|---|---|
| Returned the sign-in form | Verify the email and password directly in the Secure portal and check the values in the running container. |
| Additional verification | Check the browser login flow. The adapter cannot complete extra verification. |
| Multiple customer accounts | The connector stops before selecting an account. Automatic selection is unsupported. |
| Signed-in navigation but no customer link | Check for a property selector or a changed landing page. |
| Unrecognised login response | Check the portal for a notice. Report the message without private account data. |
| Login paused | Wait the displayed time. The original reason remains visible and no login is retried while paused. |

To compare the values provided by Portainer with known working Secure credentials,
open a trusted interactive console inside your own container and run
`python -m provider.check_config`. Both prompts are hidden. The check is local,
prints only match status and makes no login requests. A match confirms that the
container received the intended values, not that Powershop accepts them.
If a value differs, check the stack variable mapping and recreate the container.
If the portal reports a lock or extra verification, stop automated retries and
check the account directly. Never paste credentials into chat or issue reports.

The connector checks the final URL and same-site customer links. If a signed-in
overview has no customer link, it can follow one known read-only navigation link.
Do not share passwords, cookies or raw login pages in troubleshooting reports.

### Nginx reverse proxy

Use the [complete TLS server block](examples/nginx.conf) inside the Nginx http context.
Replace the hostname and certificate paths. Test with `nginx -t` before reloading.
For Nginx running on the Docker host, leave the loopback upstream unchanged.
For containerised Nginx attach both services to a shared user-defined Docker network,
remove the published ports and use `proxy_pass http://powershop-mcp:8000;` instead.
Keep the upstream Host header set to localhost:8000 for the MCP host check.

Connect to https://powershop-mcp.example.com/mcp with an Authorization header
containing `Bearer <MCP_TOKEN>`. The proxy forwards the caller's token.
Do not hardcode it in Nginx. Clients requiring OAuth need a separate authenticated gateway.
A request without credentials should return 401. Other paths return 404.
Use a trusted private network or VPN where possible.

## Local stdio alternative

With Python 3.12, run these commands from the project folder.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m unittest -v
python app.py login
python app.py
```

Configure your client to launch the virtual environment's Python with the absolute
path to app.py. Set DATA_DIR to the absolute login data folder if the working
directory differs. The default is ./data. Stdio trusts the invoking local user.

## Privacy and maintenance

Use one server per account and property. The refresh token is stored in plaintext
in a restricted session file. Protect the volume, backups and .env. The underlying
login may have broader rights than the MCP tools. Never post codes, account data,
tokens or session files in issues. Any authorised client can read household usage.
Stop the service before switching accounts. To remove local credentials, stop the
service and delete the session file or run docker compose down -v for a dedicated
stack. Removing local credentials does not revoke remote sessions.

## Credits

MIT. The client in provider/ adapts the MIT-licensed
[PMKA Home Assistant integration](https://github.com/PMKA/powershop-nz/tree/4ca7f1740b50f638d758548a464708b02067bfb6).
Its licence is preserved in provider/LICENSE. The Firebase project identifier
comes from the upstream public client and does not authenticate an account.
