# Bench day runbook (HA box + USB Wi-Fi adapter)

One page for the first robot session from the Home Assistant box. Do the steps in order and stop at any **STOP** line. Every command is read-only or bench-bounded. Nothing here plays sound on the robot, enables the control app's robot path (it has none) or involves the cat.

**Ground rules for the whole session**

- Tiri is out of the room, with the door closed, from step 3 to the end.
- The robot sits on a stand with both wheels clear of the floor and the jump mechanism clear of hands. The robot's power switch is within reach. **Switching the robot off is the emergency stop.**
- One person watches the wheels during every motion step.
- If anything surprises you, switch the robot off first, then write down what happened.
- Results go to `local/bench-day/` on the HA box (ignored by git). Camera recordings stay there; do not upload footage.

## 0. Before starting (home LAN, about 10 minutes)

From the laptop: `ssh bu` (the HA box). Use `tmux new -s bench` so a dropped SSH session does not lose the shell. If SSH drops during a motion step, the driving process dies. That is the process-kill case, so switch the robot off.

```sh
cd ~ && (test -d tiri-parrot || git clone https://github.com/a-tsygankov/tiri-parrot) && cd tiri-parrot
git switch main && git pull --ff-only
python3 --version                      # 3.11 or newer (Ubuntu 24.04: 3.12)
mkdir -p local/bench-day && LOG=local/bench-day/$(date -u +%Y%m%dT%H%MZ).jsonl && echo "$LOG"
python3 -m unittest discover -s tests 2>&1 | tail -3          # expect OK (some skips)
python3 -m tiri_parrot.demo | tail -1                          # ends "latched"
python3 -m tiri_parrot.bench | tee -a "$LOG"                   # simulation, no socket
python3 -m tiri_parrot.stop_harness | tee -a "$LOG"            # simulation, no socket
```

**STOP** if the tests fail or the demo does not end latched.

## 0b. Phone console through Cloudflare (optional, no robot)

Only if the tunnel and Access are set up (DEPLOY-HA.md, "Remote access with Cloudflare Tunnel and Access"). The robot steps below do not depend on it; they run from the shell.

```sh
systemctl is-active tiri-control tiri-cloudflared                   # both "active"
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/api/v1/status   # 403: no Access token, refused
curl -s http://127.0.0.1:8765/api/v1/health                          # {"ok": true, ...}
```

On the phone, on mobile data (Wi-Fi off) to prove it works from outside: open `https://<tiri.example.com>`, sign in with the one-time code, and check the page shows "live" and SIMULATION. Press STOP and check the event list shows the stop. Then in a private window open the same address and check it asks to sign in rather than showing the console. Record both results in the results table.

**STOP** using the tunnel if the 127.0.0.1 status request answers 200 with Access configured, or the private window shows the console without signing in.

## 1. Battery and robot preparation

1. Inspect the battery for swelling or damage. **STOP** if you see any.
2. Charge fully. The last reading was 8 %. The bench tools refuse motion below 30 % reported.
3. Unplug the charger. Put the robot on the stand, wheels clear.

## 2. Plug in the adapter and find its name

```sh
lsusb | tail -5
sudo dmesg | tail -20                   # driver messages for the new device
nmcli device status                     # look for a new "wifi" device, e.g. wlx00c0ca...
AD=wlx...                               # set to that device name
nmcli device show "$AD" | head -5
```

**STOP** if no new Wi-Fi device appears (driver missing). Note the adapter model and `lsusb` line in the journal.

## 3. Join the robot's Wi-Fi on the adapter only

Power on the robot and wait for the green eye LEDs. Then:

```sh
sudo nmcli device wifi rescan ifname "$AD"
nmcli -f SSID,SIGNAL,SECURITY device wifi list ifname "$AD"      # find the robot's network name
ROBOT_SSID='exact robot network name'
sudo nmcli connection add type wifi ifname "$AD" con-name tiri-robot ssid "$ROBOT_SSID" \
  connection.autoconnect no ipv4.method auto ipv4.never-default yes ipv6.method disabled
sudo nmcli connection up tiri-robot
eval "$(python3 -m tiri_parrot.netcheck --iface "$AD" --export)" && echo "BIND=$BIND ROBOT=$ROBOT"
python3 -m tiri_parrot.netcheck --iface "$AD" --robot "$ROBOT"   # full report, keep it private
ip route show default                                            # must still be eno1 only
```

`netcheck` makes no changes and sends nothing to the robot. It fails unless the adapter has one private address, the robot address (the access point's DHCP server) is on that subnet and routed on-link through the adapter, and no default route uses the adapter. **STOP** if it fails, or if the robot network asks for a password you don't expect. Never turn on connection sharing or bridging, and never add a LAN route to the robot subnet.

## 4. Read-only reads (no motion)

Settings first, in a fresh session (HANDOFF.md):

```sh
python3 -m tiri_parrot.diagnostics --live --settings --bind "$BIND" --robot "$ROBOT" --seconds 3 | tee -a "$LOG"
python3 -m tiri_parrot.diagnostics --live --bind "$BIND" --robot "$ROBOT" --seconds 3 | tee -a "$LOG"
```

Expect `"discovery": "accepted"`. The first line gives firmware version, volume and audio theme (null means not received). The second gives `battery_percent` and the camera state. **STOP** and charge if the battery is unknown or below 30 %.

## 5. Ten-second camera recording (no motion)

```sh
python3 -m tiri_parrot.video record --live --enable-stream --bind "$BIND" --robot "$ROBOT" --seconds 10 | tee -a "$LOG"
CLIP=local/recordings/$(ls local/recordings | tail -1) && ls "$CLIP" | head && du -sh "$CLIP"
```

`--enable-stream` sends only the stream-enable command. Zero frames is inconclusive, not a failure. Keep the clip local. Cat detection on the clip (OpenCV add-on, VIDEO.md) can run later, offline.

## 6. Zero-only session (no motion)

```sh
python3 -m tiri_parrot.bench --live --bind "$BIND" --robot "$ROBOT" | tee -a "$LOG"
```

Expect `"ready": true` and `"nonzero_frames": 0`. The wheels must not move. **STOP** if they do: switch the robot off.

## 7. One tiny pulse (wheels off the floor)

Hands clear, one person watching the wheels:

```sh
python3 -m tiri_parrot.bench --live --bind "$BIND" --robot "$ROBOT" \
  --allow-tiny-motion --wheels-off-floor --speed 5 --pulse 0.3 | tee -a "$LOG"
```

Type `WHEELS OFF FLOOR` when asked. The script runs 1 s zero, a 0.3 s forward pulse at 5 %, 1 s zero, the same turn pulse, 1 s zero, then stop. Write down what the wheels did and whether they stopped after each pulse. **STOP** if a wheel keeps turning after a pulse.

## 8. Process-kill stop test (the key unknown)

This answers whether the stock firmware stops on its own when commands stop arriving.

```sh
python3 -m tiri_parrot.stop_harness --live-process-kill --bind "$BIND" --robot "$ROBOT" \
  --wheels-off-floor --speed 5 --observe-seconds 3 | tee -a "$LOG"
```

Type the confirmation when asked. The harness starts a tiny forward command in a child process, kills it, waits 3 s, then opens a zero-only session and reads the reported motor speed before and after sending zeros. **Watch the wheels during the 3 s window** and note: did they stop by themselves, and roughly how fast (well under a second, about a second, or not at all)?

If the wheels keep turning until the recovery session or power-off, the firmware has no usable command watchdog. Cat operation then stays prohibited until an independent hardware stop exists (ARCHITECTURE.md). That is a valid result. Record it.

## 9. Sound check (no robot, no cat)

From the sound plan (SOUND-PLAN.md):

```sh
python3 -m tiri_parrot.sounds --out local/sounds --check        # expect 15 clips, 0 violations
aplay -q local/sounds/rustle-1.wav                              # through the speaker you plan to use
```

Measure `rustle-1` once at about 1 m with a phone SPL meter (target 45–55 dB(A)) and note the volume setting. Listen to all 15 clips and mark any to drop. Do not play anything on the robot. Robot playback needs separate approval.

## 10. Wrap up

```sh
sudo nmcli connection down tiri-robot      # adapter leaves the robot network
ip route show default                      # still eno1 only
```

Switch the robot off and put it on the charger. Send back the lines in `$LOG`, plus your notes on:

| Check | Result |
|---|---|
| Tunnel: console over mobile data / private window asks to sign in / direct 403 | |
| Adapter model and driver | |
| netcheck ok | |
| Firmware, volume, theme | |
| Battery % (start / end) | |
| Video frames in 10 s | |
| Zero-only: wheels still | |
| Pulse: wheels moved and stopped | |
| Process kill: stopped by itself? how fast? | |
| Sound: dB(A) at 1 m, volume setting, clips to drop | |

The next agent session records these in JOURNAL.md and HANDOFF.md, with simulator, bench and real results kept apart.
