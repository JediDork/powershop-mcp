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

## Docker Compose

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
If using the stack console instead, run **python app.py login** inside the running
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
