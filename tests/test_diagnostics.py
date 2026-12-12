import io
import json
import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from tiri_parrot import diagnostics as diag


class DiagnosticsTests(unittest.TestCase):
    def test_default_never_opens_socket(self):
        with patch.object(socket, "socket", side_effect=AssertionError), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(diag.main([]), 0)
        self.assertEqual(json.loads(output.getvalue()), {"mode": "dry-run", "network_attempted": False})

    def test_public_multicast_wildcard_and_hostname_rejected(self):
        for target in ("8.8.8.8", "239.1.2.3", "0.0.0.0", "robot.local"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                diag.endpoint(target)

    def test_discovery_handles_split_reply_and_refusal(self):
        sock = Mock()
        sock.recv.side_effect = [b'{"status":0,', b'"c2d_port":54321}\0']
        self.assertEqual(diag.discovery(sock, 5555, float("inf")), 54321)
        for response in (b'{"status":1}', b'{"status":false,"c2d_port":1234}',
                         b'{"status":0,"c2d_port":0}', b'[]', b'x\0', b''):
            with self.subTest(response=response), self.assertRaises(ValueError):
                sock.recv.side_effect = [response]
                diag.discovery(sock, 5555, float("inf"))

    def test_malformed_and_unknown_data(self):
        report = {"malformed_datagrams": 0, "battery_percent": None, "camera_fragments_received": 0}
        for packet in (b'x', bytes(7), bytes.fromhex('047e00ff000000')):
            self.assertEqual(list(diag.frames(packet, report)), [])
        self.assertEqual(report["malformed_datagrams"], 3)
        diag.record(4, 126, bytes.fromhex("00050100ff"), report)
        diag.record(3, 125, bytes.fromhex("01000001012a"), report)
        self.assertIsNone(report["battery_percent"])
        self.assertEqual(report["camera_fragments_received"], 0)

    def test_loopback_robot_and_outbound_allowlist(self):
        self.check_loopback(settings=False)

    def test_settings_query_and_outbound_allowlist(self):
        self.check_loopback(settings=True)

    def test_reject_malformed_settings_and_unrelated_identifiers(self):
        report = {"firmware_version": None, "audio_theme": None, "audio_volume_percent": None}
        for packet in (b"\x00\x03\x03\x00" + b"1.99\0missing-terminator",
                       b"\x00\x03\x03\x00" + b"1\nprivate\0rev\0",
                       bytes.fromhex("030d0000ff"), bytes.fromhex("030d0100ffffffff"),
                       b"\x00\x03\x04\x00private-serial\0"):
            diag.record(4, 126, packet, report)
        self.assertTrue(all(value is None for value in report.values()))

    def test_settings_end_keeps_missing_readings_unknown(self):
        report = {"settings_end_observed": False, "firmware_version": None, "audio_theme": None}
        for packet in ("00050000", "0003000001"):
            diag.record(4, 126, bytes.fromhex(packet), report)
        self.assertFalse(report["settings_end_observed"])
        diag.record(4, 126, bytes.fromhex("030d000000"), report)
        diag.record(4, 126, bytes.fromhex("00030000"), report)
        self.assertTrue(report["settings_end_observed"])
        self.assertEqual(report["audio_volume_percent"], 0)
        self.assertIsNone(report["firmware_version"])
        self.assertIsNone(report["audio_theme"])

    def test_silent_peer_leaves_readings_unknown(self):
        for settings in (False, True):
            with self.subTest(settings=settings):
                self.check_loopback(settings=settings, silent=True)

    def test_peer_traffic_without_readings(self):
        robot = "127.0.0.1"
        with patch.object(socket, "socket") as udp_factory, patch.object(socket, "create_connection") as tcp_factory:
            udp = udp_factory.return_value.__enter__.return_value
            udp.getsockname.return_value = (robot, 43210)
            tcp = tcp_factory.return_value.__enter__.return_value
            tcp.recv.return_value = b'{"status":0,"c2d_port":54321}'
            udp.recvfrom.side_effect = [
                (bytes.fromhex("018b070800000000"), ("127.0.0.2", 54321)),
                (b"short", (robot, 54321)),
                (bytes.fromhex("018a070800000000"  # wrong buffer
                               "018b070800000001"  # wrong echoed sequence
                               "018b07090000000000"  # extra byte
                               "027f000b000000ffffffff"), (robot, 54321)),
                TimeoutError(),
            ]
            report = diag.observe(1, robot, robot)
        self.assertFalse(report["request_ack_observed"])
        self.assertEqual(report["peer_datagrams_received"], 2)
        self.assertEqual(report["malformed_datagrams"], 1)
        self.assertIsNone(report["battery_percent"])
        self.assertIsNone(report["camera_state"])
        udp.sendto.assert_called_once_with(diag.STATE_REQUEST, (robot, 54321))

    def test_settings_ack_without_settings_events(self):
        self.check_loopback(settings=True, ack_only=True)

    def check_loopback(self, settings, silent=False, ack_only=False):
        with socket.socket() as tcp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            tcp.bind(("127.0.0.1", 0))
            tcp.listen()
            tcp.settimeout(2)
            udp.bind(("127.0.0.1", 0))
            udp.settimeout(2)

            def robot():
                conn, _ = tcp.accept()
                with conn, conn.makefile("rb") as inbound:
                    conn.settimeout(2)
                    message = bytearray()
                    while (symbol := inbound.read(1)) not in (b"\0", b""):
                        message.extend(symbol)
                    request = json.loads(message)
                    self.assertEqual(set(request), {"d2c_port", "controller_name", "controller_type"})
                    port = udp.getsockname()[1]
                    conn.sendall(json.dumps({"status": 0, "c2d_port": port}).encode() + b"\0")
                query, address = udp.recvfrom(100)
                self.assertEqual(address[1], request["d2c_port"])
                expected_query = "040b000b00000000020000" if settings else "040b000b00000000040000"
                self.assertEqual(query.hex(), expected_query)
                if ack_only:
                    udp.sendto(bytes.fromhex("018b070800000000"), address)
                if silent or ack_only:
                    udp.settimeout(0.2)
                    with self.assertRaises(TimeoutError):
                        udp.recvfrom(100)
                    return
                if settings:
                    udp.sendto(bytes.fromhex("027f001500000000030300312e39392e3000485700"
                                             "027f010c000000030d000022"
                                             "027f020f000000030d010002000000"
                                             "027f030b00000000030000"), address)
                # Two events and one synthetic ARStream fragment share a datagram.
                udp.sendto(bytes.fromhex("047e070c000000000501004a"
                                         "047e080f0000000313000001000000"
                                         "037d000f0000000100000001abcdef"), address)
                self.assertEqual(udp.recvfrom(100)[0].hex(), "01fe000800000007")
                self.assertEqual(udp.recvfrom(100)[0].hex(), "01fe010800000008")
                udp.settimeout(0.2)
                with self.assertRaises(TimeoutError):
                    udp.recvfrom(100)

            with ThreadPoolExecutor(max_workers=1) as pool:
                done = pool.submit(robot)
                result = diag.observe(0.4, "127.0.0.1", "127.0.0.1", tcp.getsockname()[1], settings=settings)
                done.result()
        missing = silent or ack_only
        if settings:
            self.assertEqual(result.pop("settings_end_observed"), not missing)
            self.assertEqual(result.pop("firmware_version"), None if missing else "1.99.0")
            self.assertEqual(result.pop("audio_theme"), None if missing else "insect")
            self.assertEqual(result.pop("audio_volume_percent"), None if missing else 34)
        self.assertEqual(result, {"mode": "live", "discovery": "accepted", "battery_percent": None if missing else 74,
                                  "camera_state": None if missing else "disabled", "camera_fragments_received": int(not missing),
                                  "request_ack_observed": ack_only,
                                  "peer_datagrams_received": 0 if silent else (2 if settings and not ack_only else 1),
                                  "malformed_datagrams": 0})
