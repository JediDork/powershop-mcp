# Powershop MCP · New Zealand

Connect your Powershop NZ account to an AI assistant and explore your electricity costs, Powerpacks and consumption using natural language.

Powershop MCP is an unofficial, self-hosted, read-only [Model Context Protocol](https://modelcontextprotocol.io/) server. Run it in Docker or locally with Python. Home Assistant is not required.

## What you can do

Ask your assistant questions such as:

- "Are there any Powerpacks discounted by at least 20%?"
- "Which available Powerpack offers the biggest percentage saving?"
- "How much electricity have I prepaid?"
- "Prepare this Powerpack for me to purchase."
- "How much electricity did I use yesterday?"

Available features depend on the Powershop platform you connect to. The server never places orders, modifies your cart or changes your account.

## Choose your platform

| Feature | [Secure portal](https://secure.powershop.co.nz) | [App portal](https://app.powershop.nz) |
|---|---|---|
| Sign-in | Email and password | Email verification code |
| Account balance | Yes | Yes |
| Current Shop offers and discounts | Yes | No |
| Shop change alerts via an external scheduler | Yes | No |
| Purchase quotes for manual checkout | Yes | No |
| Power coverage and cost estimates | Yes | No |
| Redeemable owned packs | No (use portal history) | Yes |
| Daily and hourly consumption | No | Yes |
| Compare consumption with an energy monitor | No | Yes |

**Choose Secure for Powerpack shopping and discount alerts, or App for detailed consumption history.** You need working credentials for the chosen portal.

The App API does not expose Shop offers. Shop tools remain visible but return `available: false`; this is not an empty Shop. Owned packs are not offers for sale.

> Experimental and independent of Powershop. A live Secure account test verified sign-in, Shop listings, coverage, billing and a purchase quote. No order was placed. App login and scheduled monitoring were outside that test. Powershop's private interfaces may change.

## Quick start

### 1. Generate an MCP token

You will need Docker Compose v2 or Portainer, your Powershop credentials, and an MCP client that supports Streamable HTTP with bearer authentication.

Generate a separate secret for the MCP server. On Linux, macOS or a NAS with OpenSSL:

```sh
openssl rand -hex 32
```

On Windows PowerShell (including 5.1):

```powershell
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
```

Keep the resulting 64-character token private. It is not your Powershop password.

### 2. Deploy with Portainer or Docker Compose

Create a Portainer stack using [compose.portainer.yaml](compose.portainer.yaml), or paste:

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

Enter these values in the Portainer **Environment variables** section:

| Variable | Secure | App |
|---|---|---|
| `MCP_TOKEN` | Generated token | Generated token |
| `POWERSHOP_EMAIL` | Your login email | Your login email |
| `POWERSHOP_PASSWORD` | Your login password | Leave empty or omit |

Enter the values without surrounding quotes or the word Bearer. Do not embed credentials in the stack YAML.

For command-line Docker Compose, save the published-image example as your Compose file, supply the variables through your shell or a protected `.env` file, and run `docker compose up -d`.

Before deploying, configure [LAN access](#lan-access) if your client is on another machine. The example publishes port 8020 on all host interfaces; restrict it with a firewall. For host-only access, change the port mapping to `127.0.0.1:8020:8000`.

Deploy the stack and retain its named volume across updates.

### 3. Authenticate with Powershop

Follow only the instructions for your chosen platform.

#### Secure: email and password

A nonempty `POWERSHOP_PASSWORD` automatically selects Secure mode. Login occurs on the first data request. Cookies are held in process memory.

No email verification code or console login is necessary. Continue to step 4.

#### App: one-time email code

With no password configured, the server selects App mode. If there is no saved session or pending request, deployment requests a code from Powershop.

1. Open an interactive console in the running container.
2. Run `python submit_code.py`.
3. Enter the code requested by this container at the hidden prompt, not a code from a separate browser login.
4. Look for `session_saved`.

The server saves its refresh token and selected account/property in the persistent volume, not the code. It refuses further codes while configured. Alternatively, submit the code through the `complete_login` tool in a trusted private tool form that does not retain inputs. Do not send verification codes in chat.

If the email does not arrive, check spam and container logs. For expired codes or multiple properties, see [App login recovery](#app-login-recovery).

### 4. Connect and verify

For an MCP client on the Docker host, use:

| Setting | Value |
|---|---|
| Transport | Streamable HTTP |
| Endpoint | `http://127.0.0.1:8020/mcp` |
| Authentication | Bearer token |
| Token | Your `MCP_TOKEN` |

Connect, list the tools, then call:

1. `capabilities` — confirms the configured platform and supported features.
2. `billing_summary` — confirms that Powershop data can actually be retrieved.
3. Secure: `get_shop_offers` with `{}`. App: `get_owned_packs`.

A successful `capabilities` response alone does not confirm Powershop login.

## Connect from other devices and AI assistants

### LAN access

For Postman or another client on a different machine, add the following entry inside the service's existing `environment` section before deploying:

```yaml
      MCP_ALLOWED_HOSTS: "192.0.2.10:8020"
```

Replace the example address with the Docker host IP or DNS name and the actual published port. Use exact host or host:port entries, separated by commas, without a scheme or path. This validates the destination Host header, not the client's IP.

Use the endpoint `http://192.0.2.10:8020/mcp` with Streamable HTTP and your bearer token. Let the client derive Host from the URL and leave Origin unset or empty. Supplied origins are validated by the MCP SDK.

A Portainer variable must also be referenced in the stack to reach the container. Recreate the container after configuration changes.

### Remote access via HTTPS

Use the supplied [Nginx TLS configuration](examples/nginx.conf). Include it in the Nginx HTTP context, replace the hostname and certificate paths, then run `nginx -t` before reloading.

For Nginx on the Docker host, bind the published port to loopback. For containerised Nginx, attach both containers to a shared user-defined Docker network, remove the published ports and use `proxy_pass http://powershop-mcp:8000;`. Keep the upstream Host header set to `localhost:8000`.

The resulting endpoint is similar to `https://powershop-mcp.example.com/mcp`. The proxy forwards the client's Authorization header; do not hardcode your bearer token in Nginx. Requests without valid credentials return 401; other paths return 404.

### ChatGPT, Claude and other MCP clients

Add a custom remote MCP server or connector in your client's settings, using the HTTPS endpoint above.

- Select Streamable HTTP where a transport option is offered.
- Configure `Authorization: Bearer <MCP_TOKEN>` through a secure authentication setting if the client supports it.
- Discover the tools and run the verification calls from step 4.

Client features and authentication support vary. The server does not implement OAuth; a client that requires OAuth or cannot send a custom bearer token needs a compatible authenticated gateway. Do not remove authentication to make a connection work. Cloud-hosted clients also need a reachable endpoint.

Postman and other compatible direct HTTP clients can use the local or LAN endpoint for testing.

## Usage examples

### Find discounted Powerpacks (Secure)

Ask: "Show me Powerpacks discounted by at least 20%."

Call `get_shop_offers` with `{"min_discount_pct": 20}`. Offers are ranked by percentage savings (saving divided by face value). Only the default Shop listing is read. Future packs may restrict when credit becomes usable.

### Monitor new offers (Secure)

Ask an external scheduler or AI automation to call `check_shop_changes` periodically and notify you when `new_or_changed` contains offers.

The first successful poll returns all qualifying packs. Later polls compare with the last successful poll at the same threshold (default 10%). Monitoring state is shared by clients using the same volume. Provider errors are not empty listings. The MCP itself does not schedule checks or deliver notifications.

### Prepare a purchase (Secure)

Choose an offer ID from the Shop and call `prepare_purchase` with that ID and the desired quantity. The server reloads the listing, checks the detail page price, value and quantity limit, and returns a non-binding quote with a private review URL.

The account holder must open the link, review timing, eligibility, price, cart and payment, and finish checkout in Powershop. No MCP call or chat approval can execute a purchase.

### Check electricity coverage (Secure)

Use `get_power_coverage` for daily estimated usage, cost and the uncovered amount when shown. These estimates are not an invoice balance or running debt; use `billing_summary` for billing information.

### Review or compare consumption (App)

Use dates in YYYY-MM-DD format, interpreted in Pacific/Auckland time. For example, `hourly_usage` with `{"day":"2025-03-02"}`.

Use `daily_usage` for 1–62 inclusive days and `compare_usage` with the full combined kWh total from your own monitor for the same completed dates and property. The server does not connect to your monitor. A negative difference means the monitor recorded less.

Missing intervals are null and prevent comparison. Quality flags are returned when available; estimates and incomplete meter updates can affect totals. Check against a bill before drawing conclusions. Controlled/uncontrolled breakdowns and tariff estimates are not provided.

## MCP tool reference

| Tool | Platform | Parameters |
|---|---|---|
| `capabilities` | Both | None |
| `billing_summary` | Both | None |
| `get_shop_offers` | Secure | `min_discount_pct` (default 0) |
| `check_shop_changes` | Secure | `min_discount_pct` (default 10) |
| `prepare_purchase` | Secure | `offer_id`, `quantity` (default 1) |
| `get_power_coverage` | Secure | None |
| `get_owned_packs` | App | None; up to 100 redeemable packs, with a more-results flag |
| `daily_usage` | App | `start`, `end` |
| `hourly_usage` | App | `day` |
| `compare_usage` | App | `start`, `end`, `monitor_kwh` |
| `complete_login` | App | `code` (private login only) |

## Configuration reference

| Environment variable | Purpose / default |
|---|---|
| `MCP_TOKEN` | Required for HTTP; random ASCII secret of at least 32 characters |
| `POWERSHOP_EMAIL` | Account login email |
| `POWERSHOP_PASSWORD` | Secure password; empty for App |
| `POWERSHOP_PLATFORM` | Optional override: `secure` or `app`; otherwise determined by password |
| `MCP_ALLOWED_HOSTS` | Optional comma-separated additional Host entries |
| `DATA_DIR` | Persistent state folder; `/data` in Docker, `data` locally |
| `POWERSHOP_OTP` | Optional App verification code for custom deployments; prefer the hidden prompt |
| `POWERSHOP_REQUEST_ID` | App code-request identifier; default `1` |
| `POWERSHOP_PROPERTY_INDEX` | Optional App property selection |
| `POWERSHOP_IMAGE` | Image name for the local-build Compose file; default `powershop-mcp:local` |

Optional variables must be passed to the container explicitly. The container runs as UID 10001 and listens on port 8000 internally. Use a separate stack and volume per account/property; never run two instances against the same volume.

## Troubleshooting

### MCP connection

| Symptom | What to check |
|---|---|
| 401 Unauthorized | Bearer token matches `MCP_TOKEN`. |
| 403 Forbidden | Client or proxy supplied an untrusted Origin. |
| 421 Misdirected Request | Match Host, including port, to `MCP_ALLOWED_HOSTS`. |
| Tools list works but billing fails | Check the platform, Powershop login and container logs. |
| Data directory permission denied | Ensure the mounted directory is writable by UID 10001. |

A tool error from Postman means the request reached MCP; test provider access separately.

### Secure sign-in

Secure requires one unambiguous account and a supported server-rendered sign-in form. Extra verification and automatic account selection are unsupported.

| Symptom | Next step |
|---|---|
| Returned the sign-in form | Verify credentials directly in the Secure portal and check container values. |
| Additional verification | Check the browser login flow; the adapter cannot complete extra verification. |
| Multiple customer accounts | Automatic selection is unsupported. |
| Signed-in navigation but no customer link | Check for a property selector or changed landing page. |
| Unrecognised login response | Check the portal for notices and report the error without private data. |
| Login paused | Wait for the five-minute cooldown; the original failure reason remains visible. |

To check the values received by the container, run `python -m provider.check_config` from its trusted interactive console. Both prompts are hidden. It prints match status only and does not contact Powershop.

For passwords typed directly into Compose YAML, escape each literal dollar sign as two dollar signs. For example, `Demo$Value&7` becomes `Demo$$Value&7`. Double quotes alone do not prevent interpolation. Prefer separate Portainer variables, and verify the effective value with the local checker.

Stop automated retries if the portal reports a lock or additional verification. Never share credentials, cookies or raw login pages in issue reports.

### App login recovery

Each pending code request permits one verification attempt. For a rejected or expired code, multiple properties, or replacement of an expired session, open an interactive container console, run `python app.py login`, follow the prompts and restart the container. Keep the same volume.

## Build from source

The supplied [compose.yaml](compose.yaml) builds the image locally. With Docker Compose v2:

```sh
git clone https://github.com/JediDork/powershop-mcp.git
cd powershop-mcp
umask 077
echo "MCP_TOKEN=$(openssl rand -hex 32)" > .env
docker compose build
```

For Secure, supply the email and password through the environment or protected `.env`, then run `docker compose up -d`.

For App, leave the password empty and run `docker compose run --rm powershop login` in an interactive terminal. Enter your email, code and property if prompted. Then run `docker compose up -d`.

The workflow attempts to publish linux/amd64 images to GHCR on main after tests. Registry visibility is independent of repository visibility; local builds do not need registry access.

### Local stdio alternative

With Python 3.12:

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m unittest -v
```

For App, run `python app.py login` interactively. For Secure, set the email and password environment variables instead. Then run `python app.py` to start the stdio server.

Configure your MCP client to launch the virtual environment's Python with the absolute path to `app.py`. Set `DATA_DIR` to the absolute login data directory if the working directory differs. Stdio trusts the invoking local user.

## Security, privacy and maintenance

- Never expose port 8020 directly to the internet. Use a trusted private network, VPN or authenticated HTTPS proxy.
- Protect your MCP token, credentials, environment files, backups and persistent volume. Docker administrators can inspect environment variables.
- App refresh tokens are stored in plaintext in a restricted session file. Any authorised MCP client can read household usage, and the underlying Powershop login may have broader rights than the read-only MCP tools.
- Keep the existing stack name and volume mapping on upgrades, including `session:/data` for local Compose deployments.
- Stop the server before switching accounts. To remove local App credentials, stop the server and delete its session file, or use `docker compose down -v` for a dedicated stack (this also deletes monitoring state). Local deletion does not revoke remote sessions.
- Do not include private account information, codes, tokens or session files in bug reports.

## Licence and credits

[MIT](LICENSE). The client in `provider/` adapts the MIT-licensed [PMKA Home Assistant integration](https://github.com/PMKA/powershop-nz/tree/4ca7f1740b50f638d758548a464708b02067bfb6). Its licence is preserved in [provider/LICENSE](provider/LICENSE). The Firebase project identifier comes from the upstream public client and does not authenticate an account.
