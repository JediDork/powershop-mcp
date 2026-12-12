# Powershop MCP · New Zealand

Unofficial, self-hosted, read-only Model Context Protocol server for accounts on
[app.powershop.nz](https://app.powershop.nz). No Home Assistant installation required.
Experimental. Tested with synthetic data. Live account behaviour still needs verification.
The private web API may change. This project is independent of Powershop.

| Tool | Inputs | Output |
|---|---|---|
| daily_usage | start, end | Combined kWh by NZ calendar day, inclusive, up to 62 days |
| hourly_usage | day | Local hourly kWh with UTC offsets, including daylight saving |
| compare_usage | start, end, monitor_kwh | Difference from a monitor total over completed days |
| billing_summary | none | Account balance in NZD and billing dates |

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
The container runs as UID 10001, listens on 8000 and stores its login in /data.
Only port 8020 on the Docker host's loopback address is published by default.
On upgrades keep your existing stack name and volume mapping, including session:/data
if you used the local Compose file. Never run two instances against one volume.

### Example stack

Paste this into Portainer's stack editor. Supply variables under Environment variables.
Do not paste your actual credentials into the YAML or commit them to Git.

```yaml
services:
  powershop-mcp:
    image: ghcr.io/jedidork/powershop-mcp:latest
    restart: unless-stopped
    ports:
      - "${BIND_IP:-127.0.0.1}:8020:8000"
    environment:
      TZ: Pacific/Auckland
      MCP_TOKEN: "${MCP_TOKEN:?Set MCP_TOKEN first}"
      POWERSHOP_EMAIL: "${POWERSHOP_EMAIL:-}"
      POWERSHOP_OTP: "${POWERSHOP_OTP:-}"
      POWERSHOP_REQUEST_ID: "${POWERSHOP_REQUEST_ID:-1}"
      POWERSHOP_PROPERTY_INDEX: "${POWERSHOP_PROPERTY_INDEX:-}"
    volumes:
      - powershop-data:/data
volumes:
  powershop-data:
```

### Where do I get the login credentials?

You need access to the email inbox for an existing New Zealand account on
[app.powershop.nz](https://app.powershop.nz). Check that you can sign in there
first. Legacy accounts that cannot sign in on this platform are unsupported.
No developer account, Powershop API key, customer number or password is required.

* **POWERSHOP_EMAIL** is the email address you use to sign in to Powershop.
* **POWERSHOP_OTP** comes from Powershop by email after the first deployment.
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

### Sign in without a console

This uses Powershop NZ email verification. There is no password setting.

1. Use the MCP_TOKEN you generated above.
   Set MCP_TOKEN and POWERSHOP_EMAIL. Leave POWERSHOP_OTP empty. Deploy.
2. Check container logs for "Code requested". Set POWERSHOP_OTP to the emailed
   code as text, preserving leading zeroes. Keep the same email, request ID and volume.
   Update the stack promptly, recreating the container so it receives the new environment.
3. Wait for "Powershop session saved". Remove POWERSHOP_EMAIL and POWERSHOP_OTP
   from stack variables and recreate the container again. Keep MCP_TOKEN and the volume.
   The server refreshes the saved session. A saved session takes precedence over login variables.

Docker administrators can inspect environment variables and stack history.
Prefer the interactive method below on shared hosts. Never send your OTP to an MCP client.
The server can start before login finishes. Listing tools alone does not confirm login.
Call billing_summary to verify account access.

| Variable | Purpose |
|---|---|
| MCP_TOKEN | Required for HTTP. Random ASCII secret, at least 32 characters. Separate from Powershop login. |
| POWERSHOP_EMAIL | Account email during initial setup. Blank disables automatic sign-in. |
| POWERSHOP_OTP | Temporary email code for the pending request only. |
| POWERSHOP_REQUEST_ID | Defaults to 1. To resend after expiry or failure, clear the code, increment this value, redeploy, then repeat step 2. |
| POWERSHOP_PROPERTY_INDEX | Optional 1-based position across account properties. Multiple properties require explicit selection. Use interactive login if unsure. |
| BIND_IP | Portainer example only. Defaults to 127.0.0.1. Avoid publishing plain HTTP to a LAN or the internet. |

If the saved login expires, use interactive login to replace it, then restart.
To use a different property, repeat interactive login. A failed code is attempted once per request.
For updates in Portainer select the option to pull the latest image when redeploying.

### Local build and interactive login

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

Use a Streamable HTTP client at http://127.0.0.1:8020/mcp and configure its
Authorization header with Bearer followed by a space and the MCP_TOKEN value.
Only loopback is published. Browser Origin requests are rejected. Keep this
private. A remote client requires a separately secured HTTPS gateway, compatible
authentication and an upstream Host header such as localhost:8000.
No public endpoint or OAuth provider is included.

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
login may have broader rights than the four tools. Never post codes, account data,
tokens or session files in issues. Any authorised client can read household usage.
Stop the service before switching accounts. To remove local credentials, stop the
service and delete the session file or run docker compose down -v for a dedicated
stack. Removing local credentials does not revoke remote sessions.

## Credits

MIT. The client in provider/ adapts the MIT-licensed
[PMKA Home Assistant integration](https://github.com/PMKA/powershop-nz/tree/4ca7f1740b50f638d758548a464708b02067bfb6).
Its licence is preserved in provider/LICENSE. The Firebase project identifier
comes from the upstream public client and does not authenticate an account.
