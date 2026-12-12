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

The unit runs as the unprivileged `tiri` user with a read-only system, a private /tmp and only IP and Unix sockets. Settings live in `Environment=` lines: `TIRI_HOST`, `TIRI_PORT`, `TIRI_TOKEN_FILE`, `TIRI_VIDEO` (`demo` or `none`), `TIRI_SEED`, `TIRI_UI_DIR`. Change them with `sudo systemctl edit tiri-control`.

## Option B: container

```sh
docker compose -f deploy/compose.yaml up -d --build
docker compose -f deploy/compose.yaml exec tiri-control cat /data/token
```

The image builds the UI in a Node stage and runs the Python server as uid 10001 with a read-only root filesystem, all capabilities dropped and the token on the `tiri-data` volume. It uses host networking so a later bridge can reach the robot's Wi-Fi interface. A health check calls `/api/v1/health`.

## Security notes

- The app has no TLS. The token travels in clear text on the LAN, and anyone who has it can arm a session (in simulation). Keep port 8765 on the trusted home LAN; do not forward it from the router. If `ufw` is enabled: `sudo ufw allow from 192.168.1.0/24 to any port 8765 proto tcp`.
- To rotate the token, delete the token file and restart the service.
- Home Assistant may show the console in a dashboard (Webpage card) for viewing. Starting play stays in the console with the owner present. HA itself gets telemetry and request-to-play only, never start or motion (ARCHITECTURE.md layer 6).

## Later: the robot bridge

The bridge needs a USB Wi-Fi adapter on this box that joins only the robot's access point. Do not bridge or route the robot's network into the home LAN (ARCHITECTURE.md layer 1). The control server would then talk to `bench.py` on that adapter, with the robot on a stand and the cat absent, after the bench gates in HANDOFF.md. None of that is enabled here.
