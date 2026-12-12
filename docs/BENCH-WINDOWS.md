# One-laptop bench check (Windows)

Keep this file open before switching networks. Use a normal PowerShell window.

1. While on home Wi-Fi, open the repository and run the default socket-free check.

```powershell
cd C:\Workspaces\tiri-parrot
powershell.exe -NoProfile -File .\scripts\bench-wifi.ps1
```

2. With the cat out of the room, inspect the battery for damage or swelling. Disconnect the charging cable and leave USB storage unplugged. Support the chassis with both wheels clear and keep clear of the jump mechanism. When ready, power on and wait for the green **eye LEDs**. The charging LED is separate. Stock firmware controls its own startup behavior.
3. Close FreeFlight and other controllers. Keep Mobile Hotspot, Internet Connection Sharing and network bridging off. In the Windows Wi-Fi picker on the built-in adapter, join your robot's Wi-Fi network using its factory or custom name with **Connect automatically** unchecked. Stay connected if Windows reports no internet. This chat may go offline.
4. In the same PowerShell window, run the supervised check once. Enter the exact SSID you just selected when prompted. The script checks the adapter GUID, SSID and selected IPv4 route before each probe. It uses the robot AP's DHCP server address as the candidate endpoint. An accepted discovery response establishes protocol connectivity. If you have separately verified the robot IPv4, you can supply it using `-RobotIp`.

```powershell
powershell.exe -NoProfile -File .\scripts\bench-wifi.ps1 -Live
```

5. Allow up to about 20 seconds for both reads. If there is an error, stop and keep its message. If Windows blocks the script, return the error for review. Press Ctrl+C to interrupt. Use the robot's normal power button to turn it off and reconnect the laptop to home Wi-Fi.
6. Share the two JSON lines labelled `state` and `settings`, or the available line and error. They are saved in the ignored `local` directory at the path printed by the script. Preflight failures can occur before a report is created. Keep adapter details, SSID and network configuration private.

Battery percentage and camera streaming state come from the state read. Firmware version, stock volume and audio theme come from the settings read. Null means the device did not supply a recognized value during that observation window. Zero camera fragments alone is inconclusive. The script sends no motion, playback, streaming-enable or update requests. It cannot verify a working speaker or live ALSA registration.

### Settings-only comparison

When battery readiness is established and the supervised setup above is complete, a single settings query can isolate session order:

```powershell
powershell.exe -NoProfile -File .\scripts\bench-wifi.ps1 -Live -ProbeMode settings
```

This runs one discovery and one settings observation, with the same adapter and route checks. It produces one settings line. Use it as the first query in a new supervised session. A successful read would demonstrate that settings can be obtained in that condition. It would not establish the cause of an earlier silent read.

In settings mode, `settings_end_observed` reports receipt of the ARCommands AllSettingsChanged end event during the observation window. Read it alongside the individual fields. For example, a reported volume of 0 and a null firmware version mean the host received the volume and still lacks the firmware reading, even if the end event arrived. Older reports omit this field.
