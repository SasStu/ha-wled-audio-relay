import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wled_audio_relay"))

import relay  # noqa: E402

LOOPBACK = "127.0.0.1"
PACKET = b"00002\x00" + bytes(38)


def options(**overrides):
    return {"devices": [{"host": "192.0.2.10"}], "log_level": "info", **overrides}


class ParseOptionsTest(unittest.TestCase):
    def test_port_defaults_to_the_wled_sync_port(self):
        config = relay.parse_options(options())
        self.assertEqual(config.devices, (relay.Device("192.0.2.10", 11988),))

    def test_optional_settings_have_defaults(self):
        config = relay.parse_options({"devices": [{"host": "192.0.2.10"}]})
        self.assertEqual(
            (config.group, config.listen_ip, config.log_level), ("239.0.0.1", "", "info")
        )

    def test_blank_optional_settings_use_defaults(self):
        config = relay.parse_options(options(multicast_group="", listen_ip=None))
        self.assertEqual((config.group, config.listen_ip), ("239.0.0.1", ""))

    def test_devices_can_use_different_ports(self):
        config = relay.parse_options(
            options(devices=[{"host": "192.0.2.10"}, {"host": "192.0.2.11", "port": 11989}])
        )
        self.assertEqual([d.port for d in config.devices], [11988, 11989])

    def test_duplicate_devices_are_relayed_once(self):
        config = relay.parse_options(
            options(devices=[{"host": "192.0.2.10"}, {"host": " 192.0.2.10 ", "port": 11988}])
        )
        self.assertEqual(len(config.devices), 1)

    def test_invalid_options_are_rejected(self):
        cases = {
            "no devices": options(devices=[]),
            "blank host": options(devices=[{"host": " "}]),
            "multicast device would loop": options(devices=[{"host": "239.0.0.1"}]),
            "broadcast device": options(devices=[{"host": "255.255.255.255"}]),
            "group is not multicast": options(multicast_group="192.0.2.1"),
            "group is not an address": options(multicast_group="wled"),
            "listen_ip is not an address": options(listen_ip="eth0"),
        }
        for name, raw in cases.items():
            with self.subTest(name), self.assertRaises(relay.ConfigError):
                relay.parse_options(raw)


class ResolveTest(unittest.TestCase):
    def test_ip_address_is_returned_as_is(self):
        self.assertEqual(relay.resolve("192.0.2.10"), "192.0.2.10")

    def test_hostname_is_looked_up(self):
        self.assertEqual(relay.resolve("localhost"), LOOPBACK)

    def test_unknown_hostname_returns_none(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror):
            self.assertIsNone(relay.resolve("wled.invalid"))

    def test_hostname_pointing_to_multicast_is_refused(self):
        answer = [(socket.AF_INET, socket.SOCK_DGRAM, 17, "", ("239.0.0.1", 0))]
        with mock.patch("socket.getaddrinfo", return_value=answer):
            self.assertIsNone(relay.resolve("wled.example"))


class PortActivityTest(unittest.TestCase):
    def test_first_packet_reports_the_source(self):
        activity = relay.PortActivity(11988, now=0)
        with self.assertLogs("relay", "INFO") as logs:
            activity.packet("192.0.2.5", now=1)
            activity.packet("192.0.2.5", now=2)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("192.0.2.5", logs.output[0])

    def test_reports_once_when_packets_stop(self):
        activity = relay.PortActivity(11988, now=0)
        with self.assertLogs("relay", "INFO") as logs:
            activity.packet("192.0.2.5", now=1)
            activity.check(now=5)
            activity.check(now=12)
            activity.check(now=13)
        self.assertEqual(len(logs.output), 2)
        self.assertIn("stopped", logs.output[1])

    def test_hints_once_when_nothing_ever_arrives(self):
        activity = relay.PortActivity(11988, now=0)
        with self.assertLogs("relay", "INFO") as logs:
            activity.check(now=59)
            activity.check(now=61)
            activity.check(now=200)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("No audio sync packets", logs.output[0])


class RelayTest(unittest.TestCase):
    def receiver(self, address=LOOPBACK):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((address, 0))
        sock.settimeout(2)
        self.addCleanup(sock.close)
        return sock

    def start(self, *devices):
        config = relay.Config(tuple(devices), "239.0.0.1", LOOPBACK, "info")
        instance = relay.Relay(config)
        self.addCleanup(instance.close)
        return instance

    def send(self, port, payload=PACKET):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(
                socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(LOOPBACK)
            )
            sock.sendto(payload, ("239.0.0.1", port))

    def test_packet_reaches_every_device_on_the_port_unchanged(self):
        first, second = self.receiver("127.0.0.2"), self.receiver("127.0.0.3")
        port = first.getsockname()[1]
        second.close()
        second = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(second.close)
        second.bind(("127.0.0.3", port))
        second.settimeout(2)
        instance = self.start(relay.Device("127.0.0.2", port), relay.Device("127.0.0.3", port))
        with self.assertLogs("relay", "INFO"):
            self.send(port)
            instance.step(timeout=2)
        self.assertEqual(first.recv(100), PACKET)
        self.assertEqual(second.recv(100), PACKET)

    def test_zones_on_different_ports_stay_separate(self):
        one, two = self.receiver("127.0.0.2"), self.receiver("127.0.0.3")
        ports = [s.getsockname()[1] for s in (one, two)]
        instance = self.start(
            relay.Device("127.0.0.2", ports[0]), relay.Device("127.0.0.3", ports[1])
        )
        with self.assertLogs("relay", "INFO"):
            self.send(ports[1])
            instance.step(timeout=2)
        self.assertEqual(two.recv(100), PACKET)
        one.settimeout(0.2)
        with self.assertRaises(TimeoutError):
            one.recv(100)

    def test_unresolved_device_does_not_block_the_others(self):
        good = self.receiver("127.0.0.2")
        port = good.getsockname()[1]
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror):
            with self.assertLogs("relay", "WARNING"):
                instance = self.start(
                    relay.Device("wled.invalid", port), relay.Device("127.0.0.2", port)
                )
        self.send(port)
        instance.step(timeout=2)
        self.assertEqual(good.recv(100), PACKET)

    def test_hostname_keeps_last_address_when_lookup_fails_later(self):
        good = self.receiver()
        port = good.getsockname()[1]
        device = relay.Device("localhost", port)
        instance = self.start(device)
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror):
            instance.refresh_addresses()
        self.assertEqual(instance.addresses[device], LOOPBACK)

    def test_send_failure_is_logged_once_and_recovery_is_reported(self):
        device = relay.Device("192.0.2.10", 11988)
        instance = self.start(device)
        instance.sender.close()
        instance.sender = mock.Mock()
        instance.sender.sendto.side_effect = [OSError("no route"), OSError("no route"), 44]
        with self.assertLogs("relay", "INFO") as logs:
            for _ in range(3):
                instance.forward(PACKET, 11988)
        self.assertEqual(len(logs.output), 2)
        self.assertIn("no route", logs.output[0])


class MainTest(unittest.TestCase):
    def run_main(self, raw):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "options.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            return relay.main(path)

    def test_invalid_config_exits_with_error(self):
        with self.assertLogs("relay", "ERROR") as logs:
            self.assertEqual(self.run_main(options(devices=[])), 1)
        self.assertIn("device", logs.output[0])

    def test_listen_ip_of_another_machine_exits_with_error(self):
        with self.assertLogs("relay", "ERROR") as logs:
            self.assertEqual(self.run_main(options(listen_ip="192.0.2.77")), 1)
        self.assertIn("192.0.2.77", logs.output[-1])


if __name__ == "__main__":
    unittest.main()
