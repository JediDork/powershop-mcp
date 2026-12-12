#!/bin/sh
# Run on a disposable Linux Docker host after building powershop-test.
set -eu
cert=$(mktemp -d)
trap 'docker rm -f ps-proxy ps-backend >/dev/null 2>&1 || true; rm -rf "$cert"' EXIT
export MCP_TOKEN="$(openssl rand -hex 32)"
docker compose config -q
docker compose -f compose.portainer.yaml config -q
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=powershop-mcp.example.com \
  -keyout "$cert/privkey.pem" -out "$cert/fullchain.pem" 2>/dev/null
docker run -d --name ps-backend -e MCP_TOKEN -p 127.0.0.1:8020:8000 powershop-test
docker run -d --name ps-proxy --network host \
  -v "$cert:/etc/letsencrypt/live/powershop-mcp.example.com:ro" \
  -v "$PWD/examples/nginx.conf:/etc/nginx/conf.d/default.conf:ro" nginx:stable-alpine
url=https://127.0.0.1/mcp
curl -ksSf --retry 10 --retry-all-errors --retry-delay 1 \
  -H "Authorization: Bearer $MCP_TOKEN" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' "$url" | grep -q daily_usage
test "$(curl -ks -o /dev/null -w '%{http_code}' "$url")" = 401
test "$(curl -ks -o /dev/null -w '%{http_code}' "$url/other")" = 404
