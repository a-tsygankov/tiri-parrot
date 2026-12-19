import unittest

from tiri_parrot import netcheck

IFACE = "wlx00c0ca000001"


def addrs(robot_net=("192.168.2.20", 24), flags=("BROADCAST", "MULTICAST", "UP", "LOWER_UP"), extra=()):
    links = [
        {"ifname": "lo", "flags": ["LOOPBACK", "UP", "LOWER_UP"],
         "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
        {"ifname": "eno1", "flags": ["UP", "LOWER_UP"],
         "addr_info": [{"family": "inet", "local": "192.168.1.110", "prefixlen": 24}]},
        {"ifname": "docker0", "flags": ["UP"],
         "addr_info": [{"family": "inet", "local": "172.17.0.1", "prefixlen": 16}]},
    ]
    info = [] if robot_net is None else [{"family": "inet", "local": robot_net[0], "prefixlen": robot_net[1]}]
    links.append({"ifname": IFACE, "flags": list(flags), "addr_info": info + list(extra)})
    return links


ROUTE_OK = [{"dst": "192.168.2.1", "dev": IFACE, "prefsrc": "192.168.2.20", "flags": [], "uid": 0, "cache": []}]
DEFAULT_OK = [{"dst": "default", "gateway": "192.168.1.1", "dev": "eno1", "protocol": "dhcp", "metric": 100}]


class NetcheckTests(unittest.TestCase):
    def test_good_setup_passes_and_exports(self):
        r = netcheck.evaluate(IFACE, "192.168.2.1", addrs(), ROUTE_OK, DEFAULT_OK, "1")
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual((r["bind"], r["robot"]), ("192.168.2.20", "192.168.2.1"))
        self.assertTrue(any("ip_forward" in n for n in r["notes"]))

    def assertProblem(self, report, text):
        self.assertFalse(report["ok"])
        self.assertTrue(any(text in p for p in report["problems"]), report["problems"])

    def test_default_route_through_robot_adapter_fails(self):
        default = DEFAULT_OK + [{"dst": "default", "gateway": "192.168.2.1", "dev": IFACE, "metric": 600}]
        self.assertProblem(netcheck.evaluate(IFACE, "192.168.2.1", addrs(), ROUTE_OK, default), "never-default")

    def test_route_via_other_interface_or_gateway_fails(self):
        wrong_dev = [dict(ROUTE_OK[0], dev="eno1", prefsrc="192.168.1.110")]
        self.assertProblem(netcheck.evaluate(IFACE, "192.168.2.1", addrs(), wrong_dev, DEFAULT_OK), "not " + IFACE)
        via = [dict(ROUTE_OK[0], gateway="192.168.2.254")]
        self.assertProblem(netcheck.evaluate(IFACE, "192.168.2.1", addrs(), via, DEFAULT_OK), "on-link")

    def test_missing_or_down_adapter_fails(self):
        self.assertProblem(netcheck.evaluate("wlan9", "192.168.2.1", addrs(), ROUTE_OK, DEFAULT_OK), "not found")
        down = addrs(flags=("BROADCAST", "MULTICAST", "UP"))
        self.assertProblem(netcheck.evaluate(IFACE, "192.168.2.1", down, ROUTE_OK, DEFAULT_OK), "not up")
        self.assertProblem(netcheck.evaluate(IFACE, "192.168.2.1", addrs(robot_net=None), ROUTE_OK, DEFAULT_OK),
                           "0 IPv4")

    def test_robot_address_must_be_on_subnet_and_known(self):
        self.assertProblem(netcheck.evaluate(IFACE, "10.0.0.1", addrs(), ROUTE_OK, DEFAULT_OK), "not on the adapter")
        self.assertProblem(netcheck.evaluate(IFACE, "192.168.2.20", addrs(), ROUTE_OK, DEFAULT_OK), "equals")
        self.assertProblem(netcheck.evaluate(IFACE, None, addrs(), None, DEFAULT_OK), "robot address unknown")

    def test_overlapping_subnet_fails(self):
        overlap = addrs(robot_net=("192.168.1.50", 24))
        route = [dict(ROUTE_OK[0], dst="192.168.1.1", prefsrc="192.168.1.50")]
        self.assertProblem(netcheck.evaluate(IFACE, "192.168.1.1", overlap, route, DEFAULT_OK), "overlaps")

    def test_dhcp_server_from_nmcli(self):
        out = "dhcp_lease_time = 86400 | dhcp_server_identifier = 192.168.2.1 | ip_address = 192.168.2.20\n"
        self.assertEqual(netcheck.dhcp_server(out), "192.168.2.1")
        self.assertEqual(netcheck.dhcp_server("dhcp_server_identifier = 192.168.2.1\nrouters = x"), "192.168.2.1")
        self.assertIsNone(netcheck.dhcp_server("dhcp_server_identifier = nonsense"))
        self.assertIsNone(netcheck.dhcp_server(""))


if __name__ == "__main__":
    unittest.main()
