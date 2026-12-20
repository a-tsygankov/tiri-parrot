# Running the control app on the Home Assistant box

Simulation only. The server in this repository has no code path to the robot. These steps put the control app on the Home Assistant box (x86, Ubuntu 24.04, HA Supervised) so the console is reachable from a phone on the home LAN. The same box will later become the robot bridge when it has a USB Wi-Fi adapter.

Two ways to run it. Use the systemd service on this box. HA Supervised marks the install "unsupported" when Docker containers it does not manage are running ([community thread](https://community.home-assistant.io/t/unsupported-system-unsupported-software/494419)), and the plain service avoids that. The container is there for other hosts and for CI.

## Option A: systemd service (recommended on the HA box)

Needs Python 3.11 or newer (Ubuntu 24.04 ships 3.12) and, only to build the UI, Node.js 16 or newer with npm.

```sh
sudo useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin tiri
sudo git clone https://github.com/a-tsygankov/tiri-parrot /opt/tiri-parrot
sudo apt install -y nodejs npm            # build-time only
cd /opt/tiri-parrot/ui && sudo npm ci && sudo npm run build
sudo cp /opt/tiri-parrot/deploy/tiri-control.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tiri-control
sudo cat /var/lib/tiri-control/token      # the command token, created on first start
```

Open `http://homeassistant.local:8765/#token=<token>` on a phone or laptop on the LAN. The page stores the token for the browser tab and removes it from the address bar. Without the token the page is read-only, and STOP still works.

Check it with `systemctl status tiri-control`, `journalctl -u tiri-control -f` and `curl -s http://127.0.0.1:8765/api/v1/health`. A stop or restart sends SIGTERM, and the server latches an emergency stop before it exits ("Stopped (latched emergency-stop)" in the journal).

Update:

```sh
cd /opt/tiri-parrot && sudo git pull
cd ui && sudo npm ci && sudo npm run build
sudo systemctl restart tiri-control
```

Verify the deployment, not just the build: `curl -s http://127.0.0.1:8765/version.json` must show the UI version and build you just built, and `curl -s http://127.0.0.1:8765/api/v1/version` the server version and commit. Open phones and installed apps pick up the new UI by themselves (on launch, on return to the foreground, on reconnect and every 15 minutes) and show an "available" notice with Reload; see [RELEASES.md](RELEASES.md).

The unit runs as the unprivileged `tiri` user with a read-only system, a private /tmp and only IP and Unix sockets. Session logs go to `/var/lib/tiri-control/sessions` (`/data/sessions` in the container); the app's Past sessions card lists and downloads them. Settings live in `Environment=` lines: `TIRI_LOG_DIR`, `TIRI_HOST`, `TIRI_PORT`, `TIRI_TOKEN_FILE`, `TIRI_VIDEO` (`demo` or `none`), `TIRI_SEED`, `TIRI_UI_DIR`. Change them with `sudo systemctl edit tiri-control`.

## Option B: container

```sh
TIRI_BUILD=$(git rev-parse --short=12 HEAD) docker compose -f deploy/compose.yaml up -d --build
docker compose -f deploy/compose.yaml exec tiri-control cat /data/token
```

The image builds the UI in a Node stage and runs the Python server as uid 10001 with a read-only root filesystem, all capabilities dropped and the token on the `tiri-data` volume. It uses host networking so a later bridge can reach the robot's Wi-Fi interface. A health check calls `/api/v1/health`.

## LAN-only HTTPS with Caddy

Use this section for a LAN-only setup; the Cloudflare section below is the recommended way for the phone app. The console works in any phone browser over `http://`. To install it as an app (home screen icon, full screen, launches without the browser bar) the page must be served over HTTPS, because browsers only run service workers and offer install in a secure context ([MDN](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_Installable)). The LAN has no public certificate, so Caddy on the box runs a small local certificate authority, and each phone trusts its root certificate once. This also stops the token travelling in clear text.

```sh
sudo apt install -y caddy                         # Ubuntu 24.04 universe, Caddy 2.6
sudo cp /opt/tiri-parrot/deploy/Caddyfile /etc/caddy/Caddyfile   # edit the IP if it is not 192.168.1.110
sudo systemctl restart caddy
sudo systemctl edit tiri-control                  # add the two lines below, then save
#   [Service]
#   Environment=TIRI_HOST=127.0.0.1
sudo systemctl restart tiri-control
curl -s --cacert /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt https://192.168.1.110:8443/api/v1/health
```

With `TIRI_HOST=127.0.0.1` the app is reachable only through Caddy, so port 8765 is no longer open on the LAN.

Trust the root certificate on each phone (once):

- Android: open `http://192.168.1.110:8081/root.crt` in Chrome to download it, then Settings › Security and privacy › More security settings › Encryption and credentials › Install a certificate › CA certificate, and pick the file. Menu names vary a little between makers.
- iPhone: open the same link in Safari and allow the profile download, then Settings › General › VPN and Device Management › install the profile, then Settings › General › About › Certificate Trust Settings › turn on full trust for "Caddy Local Authority".

Then open `https://192.168.1.110:8443/#token=<token>` and install: Chrome menu › Add to home screen › Install on Android, or Safari Share › Add to Home Screen on iPhone. The installed app does not share the browser's storage, so on first launch paste the same link (or the token) into the Unlock box in the Session card. Tick "Remember on this device" to keep it; "Forget the token on this device" removes it, and a token the server rejects is forgotten automatically.

The Caddy root certificate is valid for years; Caddy renews the site certificate by itself. Use the IP address rather than `homeassistant.local`: some Android versions do not resolve `.local` names.

What the installed app does differently: it keeps the screen on while a session is armed or waiting for the hold (a sleeping screen would stop play), buzzes on hold and release where the phone supports it, and still lets go of the hold the moment it is switched away from, locked or closed. It caches only its own page files. Status, STOP, arming, video and sounds always go to the server; launched without a connection, it shows "offline" and every control is off.

## Remote access with Cloudflare Tunnel and Access (recommended for the phone app)

This gives the console a real HTTPS address (`https://tiri.<your-domain>`), so the phone installs the app with no certificate steps, and it works away from home. Because that address is on the internet, Cloudflare Access stands in front of it: only the email in the Access policy can sign in, with a one-time code. The box opens no router port; `cloudflared` makes an outbound connection to Cloudflare.

Three layers check every request: Access at Cloudflare's edge, `cloudflared` on the box (`originRequest.access` in `deploy/cloudflared/tiri.yml`), and the app itself (`TIRI_ACCESS_TEAM` / `TIRI_ACCESS_AUD`), which validates the Access token's signature against the team's public keys and refuses anything else with 403. Only `/api/v1/health` answers without it. STOP still needs no arming token, but it needs the Access sign-in. Arming needs both the sign-in and the token.

None of this needs a Cloudflare API token. Do not put Cloudflare credentials in the repository or its GitHub secrets.

1. **Access application** (Cloudflare dashboard, Zero Trust). Pick a team name if asked. Under Settings › Authentication keep "One-time PIN". Then Access › Applications › Add an application › Self-hosted:
   - Application domain: `tiri.<your-domain>` (the domain must be on this Cloudflare account).
   - Session duration: 1 month, so the installed app does not ask for a code every day.
   - Policy: action Allow, Include › Emails › your email only.
   - Save, then copy the **Application Audience (AUD) tag** from the application's overview.
2. **cloudflared** on the box, from Cloudflare's package repository (check [pkg.cloudflare.com](https://pkg.cloudflare.com/index.html) for the current line):

   ```sh
   sudo mkdir -p --mode=0755 /usr/share/keyrings
   curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
   echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' | sudo tee /etc/apt/sources.list.d/cloudflared.list
   sudo apt-get update && sudo apt-get install -y cloudflared
   ```
3. **Tunnel** (locally managed, so the config lives in this repository):

   ```sh
   cloudflared tunnel login                      # open the printed link, pick the domain
   cloudflared tunnel create tiri                # prints the tunnel UUID, writes ~/.cloudflared/<UUID>.json
   cloudflared tunnel route dns tiri tiri.<your-domain>
   sudo useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin cloudflared
   sudo install -d -m 0750 -o root -g cloudflared /etc/cloudflared
   sudo install -m 0640 -o root -g cloudflared ~/.cloudflared/<UUID>.json /etc/cloudflared/
   sudo install -m 0640 -o root -g cloudflared /opt/tiri-parrot/deploy/cloudflared/tiri.yml /etc/cloudflared/tiri.yml
   sudoedit /etc/cloudflared/tiri.yml           # fill in UUID, hostname, team name, AUD tag
   sudo cp /opt/tiri-parrot/deploy/cloudflared/tiri-cloudflared.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now tiri-cloudflared
   rm ~/.cloudflared/cert.pem                    # account-wide login cert; not needed to run the tunnel
   ```
4. **App**: `sudo systemctl edit tiri-control` and add:

   ```ini
   [Service]
   Environment=TIRI_HOST=127.0.0.1
   Environment=TIRI_ACCESS_TEAM=<team-name>
   Environment=TIRI_ACCESS_AUD=<aud-tag>
   Environment=TIRI_PUBLIC_URL=https://tiri.<your-domain>
   ```

   Then `sudo systemctl restart tiri-control`. The journal shows "Cloudflare Access required" and the link to open. `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/api/v1/status` must print 403. Optional: `TIRI_ACCESS_EMAILS=<your email>` repeats the policy's allowlist in the app.
5. **Phone**: open `https://tiri.<your-domain>/#token=<token>`, sign in with the emailed code, then install (Chrome › Add to home screen, or Safari › Share › Add to Home Screen). In the installed app, paste the same link into Unlock once.

Choose one front. With `TIRI_ACCESS_*` set, the app refuses requests that did not pass Access, including the LAN Caddy route above. To go back to LAN-only, remove those lines and restart.

If the internet or Cloudflare is down, the console cannot be reached: nothing can be armed and no hold can be given, so the robot does not move. Physical power-off stays the backstop. The tunnel credentials file is a secret: anyone with it can serve this hostname, though Access still guards it. Rotate it with `cloudflared tunnel delete` and create a new one if the box is compromised.

## Security notes

- Without the Caddy front the app has no TLS: the token travels in clear text on the LAN, and anyone who has it can arm a session (in simulation). Keep port 8765 (and 8443) on the trusted home LAN; do not forward it from the router. If `ufw` is enabled: `sudo ufw allow from 192.168.1.0/24 to any port 8765 proto tcp`.
- To rotate the token, delete the token file and restart the service. Phones that remembered the old token forget it on their next connection.
- A phone that remembers the token can arm sessions. Use "Forget the token on this device" on shared phones, and rotate the token if a phone is lost.
- Home Assistant may show the console in a dashboard (Webpage card) for viewing. Starting play stays in the console with the owner present. HA itself gets telemetry and request-to-play only, never start or motion (ARCHITECTURE.md layer 6).

## Later: the robot bridge

The bridge needs a USB Wi-Fi adapter on this box that joins only the robot's access point. Do not bridge or route the robot's network into the home LAN (ARCHITECTURE.md layer 1). The control server would then talk to `bench.py` on that adapter, with the robot on a stand and the cat absent, after the bench gates in HANDOFF.md. None of that is enabled here.
