# Hosting FreshGuard on Cloudflare (`freshguard.xqv91.shop`)

FreshGuard runs a **Python Streamlit dashboard (`5000`) + FastAPI + scikit-learn + USB Serial backend (`8000`) + MongoDB (`27017`)**.
Because Streamlit & PySerial run on Python (not static HTML/JS Workers), the cleanest free Cloudflare setup is a **Cloudflare Tunnel (`cloudflared`)** pointing `https://freshguard.xqv91.shop` through the local Caddy proxy (`http://127.0.0.1:8080`) with automatic Cloudflare HTTPS & WebSockets.

## 1. Verify `xqv91.shop` is Active on Cloudflare
- Check Cloudflare Dashboard -> Websites -> verify `xqv91.shop` shows **Active** (not Pending/Removed).
  *(Note: parent registry NS points to `princess.ns.cloudflare.com` and `dave.ns.cloudflare.com`, so ensure the zone exists & is active in your Cloudflare account.)*

## 2. Install `cloudflared` on Windows
```powershell
winget install --id Cloudflare.cloudflared -e
```

## 3. Option A — Token-Based Named Tunnel (Recommended, Remotely Managed)
1. In Cloudflare **Zero Trust -> Networks -> Tunnels -> Create a tunnel (`Cloudflared`)** -> name it `freshguard`.
2. Add a **Public Hostname**:
   - Subdomain: `freshguard`
   - Domain: `xqv91.shop` (or your active Cloudflare domain)
   - Service: `HTTP` -> `127.0.0.1:8080`
3. Copy the tunnel token into `FreshGuard/.env`:
   ```env
   CLOUDFLARE_TUNNEL_TOKEN=eyJh...
   FRESHGUARD_PUBLIC_URL=https://freshguard.xqv91.shop
   ```
4. Launch everything with one command:
   ```powershell
   python start.py --tunnel
   ```

## 4. Option B — Instant Unauthenticated Quick Tunnel (For Immediate Phone Access)
```powershell
python start.py --tunnel
```
When `CLOUDFLARE_TUNNEL_TOKEN` is unset, `start.py --tunnel` runs a Quick Tunnel against `http://127.0.0.1:8080` and prints a live `https://*.trycloudflare.com` link.

## 5. Connecting Telegram Notifications
1. Message `@BotFather` on Telegram -> `/newbot` -> copy the Bot Token.
2. Open your dashboard -> expand **Telegram Bot Notifications** -> paste the token, send `/start` to your bot, click **Auto-Detect Chat ID**, save, and click **Send Test Alert**.
3. While `start.py` is running, the backend polls Telegram automatically for `/status`, `/fleet`, `/alerts on`, and `/alerts off`. Once `https://freshguard.xqv91.shop` is live, you can also point a Telegram webhook at `https://freshguard.xqv91.shop/api/telegram/webhook`.
