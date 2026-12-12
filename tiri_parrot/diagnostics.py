"""Bounded, read-only Jumping Sumo bench diagnostics. Offline by default."""
import argparse
import ipaddress
import json
import re
import socket
import struct
import time

HEADER = struct.Struct("<BBBI")
# common.Common.AllStates, DATA_WITH_ACK on controller buffer 11.
STATE_REQUEST = bytes.fromhex("04 0b 00 0b000000 00040000")
# common.Settings.AllSettings, a read-only request on the same buffer.
SETTINGS_REQUEST = bytes.fromhex("04 0b 00 0b000000 00020000")


def endpoint(value):
    address = ipaddress.IPv4Address(value)
    if not any(address in net for net in PRIVATE_NETWORKS):
        raise ValueError("use an explicit private IPv4 address on the isolated adapter")
    return str(address)


PRIVATE_NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def discovery(sock, receive_port, deadline):
    request = {"controller_type": "computer", "controller_name": "tiri-diagnostics",
               "d2c_port": receive_port}
    sock.sendall(json.dumps(request).encode("ascii") + b"\0")
    data = bytearray()
    while len(data) < 8192:
        sock.settimeout(max(0.001, deadline - time.monotonic()))
        if time.monotonic() >= deadline:
            raise TimeoutError
        part = sock.recv(8192 - len(data))
        data.extend(part)
        try:
            reply = json.loads(data.rstrip(b"\0"))
        except (ValueError, RecursionError):
            if not part or b"\0" in data:
                break
            continue
        if not isinstance(reply, dict) or type(reply.get("status")) is not int or reply["status"] != 0:
            raise ValueError("discovery refused or invalid status")
        port = reply.get("c2d_port")
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError("invalid discovery port")
        return port
    raise ValueError("invalid discovery reply")


def observe(seconds, robot, bind, discovery_port=44444, *, settings=False):
    report = {"mode": "live", "discovery": "accepted", "battery_percent": None,
              "request_ack_observed": False, "peer_datagrams_received": 0, "camera_state": None, "camera_fragments_received": 0, "malformed_datagrams": 0}
    if settings:
        report.update(settings_end_observed=False, firmware_version=None, audio_volume_percent=None, audio_theme=None)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind((bind, 0))
        with socket.create_connection((robot, discovery_port), timeout=3,
                                      source_address=(bind, 0)) as tcp:
            port = discovery(tcp, udp.getsockname()[1], time.monotonic() + 3)
        target = (robot, port)
        request = SETTINGS_REQUEST if settings else STATE_REQUEST
        _, request_channel, request_seq, _ = HEADER.unpack_from(request)
        udp.sendto(request, target)
        ack_seq = 0
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:
            udp.settimeout(remaining)
            try:
                packet, peer = udp.recvfrom(65535)
            except TimeoutError:
                break
            if peer[0] != robot:
                continue
            report["peer_datagrams_received"] += 1
            for kind, channel, seq, payload in frames(packet, report):
                # ARNetwork ACKs use buffer ID + 128 and echo the sequence in their payload.
                if kind == 1 and channel == request_channel + 128 and payload == bytes([request_seq]):
                    report["request_ack_observed"] = True
                if (kind, channel) == (4, 126):
                    udp.sendto(HEADER.pack(1, 254, ack_seq, 8) + bytes([seq]), target)
                    ack_seq = (ack_seq + 1) % 256
                record(kind, channel, payload, report)
    return report


def frames(packet, report):
    offset = 0
    while offset < len(packet):
        if len(packet) - offset >= HEADER.size:
            kind, channel, seq, size = HEADER.unpack_from(packet, offset)
            if HEADER.size <= size <= len(packet) - offset:
                yield kind, channel, seq, packet[offset + HEADER.size:offset + size]
                offset += size
                continue
        report["malformed_datagrams"] += 1
        break


def record(kind, channel, data, report):
    if (kind, channel) in ((4, 126), (2, 127)):
        if "firmware_version" in report:
            record_settings(data, report)
        if len(data) == 5 and data[:4] == b"\x00\x05\x01\x00" and data[4] <= 100:
            report["battery_percent"] = data[4]
        if len(data) == 8 and data[:4] == b"\x03\x13\x00\x00":
            state = int.from_bytes(data[4:], "little")
            report["camera_state"] = {0: "enabled", 1: "disabled", 2: "error"}.get(state)
    if (kind, channel) == (3, 125) and len(data) > 5 and data[3] < data[4]:
        report["camera_fragments_received"] += 1


def record_settings(data, report):
    if data == bytes.fromhex("00 03 00 00"):  # common.SettingsState.AllSettingsChanged
        report["settings_end_observed"] = True
        return
    event, value = data[:4], data[4:]
    if event == b"\x00\x03\x03\x00":
        # Two NUL-terminated strings. Only the software version is published.
        fields = value.split(b"\0", 2)
        if len(fields) == 3 and not fields[2] and re.fullmatch(rb"[0-9][0-9A-Za-z.+_-]{0,31}", fields[0]):
            report["firmware_version"] = fields[0].decode("ascii")
    elif event == b"\x03\x0d\x00\x00" and len(value) == 1 and value[0] <= 100:
        report["audio_volume_percent"] = value[0]
    elif event == b"\x03\x0d\x01\x00" and len(value) == 4:
        theme = int.from_bytes(value, "little")
        report["audio_theme"] = {0: "default", 1: "robot", 2: "insect", 3: "monster"}.get(theme)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--settings", action="store_true",
                        help="query firmware and audio settings instead of operational state")
    parser.add_argument("--robot", type=endpoint)
    parser.add_argument("--bind", type=endpoint, help="IPv4 address assigned to the isolated robot adapter")
    parser.add_argument("--seconds", type=int, choices=range(1, 11), default=3)
    args = parser.parse_args(argv)
    if not args.live:
        print(json.dumps({"mode": "dry-run", "network_attempted": False}))
        return 0
    if not args.robot or not args.bind or args.robot == args.bind:
        parser.error("--live requires distinct --robot and --bind addresses")
    try:
        report = observe(args.seconds, args.robot, args.bind, settings=args.settings)
    except (OSError, ValueError) as exc:
        print(json.dumps({"mode": "live", "error": type(exc).__name__}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
