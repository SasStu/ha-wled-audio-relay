"""Relay WLED audio sync multicast packets to WLED devices as unicast."""

from __future__ import annotations

import ipaddress
import json
import logging
import selectors
import signal
import socket
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 11988
DEFAULT_GROUP = "239.0.0.1"
OPTIONS_PATH = Path("/data/options.json")

IDLE_SECONDS = 10
FIRST_PACKET_HINT_SECONDS = 60
DNS_REFRESH_SECONDS = 60
MAX_DATAGRAM = 2048

log = logging.getLogger("relay")


class ConfigError(Exception):
    """The options cannot be used as entered."""


@dataclass(frozen=True)
class Device:
    host: str
    port: int

    def __str__(self) -> str:
        return f"{self.host}:{self.port}"


@dataclass(frozen=True)
class Config:
    devices: tuple[Device, ...]
    group: str
    listen_ip: str
    log_level: str


def _ipv4(value: str) -> ipaddress.IPv4Address | None:
    try:
        return ipaddress.IPv4Address(value)
    except ValueError:
        return None


def _is_unicast(address: ipaddress.IPv4Address) -> bool:
    """Reject multicast (it would loop back into the relay), broadcast and 0.0.0.0."""
    return not (
        address.is_multicast
        or address.is_unspecified
        or address == ipaddress.IPv4Address("255.255.255.255")
    )


def parse_options(raw: dict) -> Config:
    devices = []
    for entry in raw.get("devices") or []:
        host = (entry.get("host") or "").strip()
        if not host:
            raise ConfigError("A device has no host. Enter its IP address or hostname.")
        address = _ipv4(host)
        if address and not _is_unicast(address):
            raise ConfigError(f"Device {host} is not the address of a single device.")
        devices.append(Device(host, entry.get("port") or DEFAULT_PORT))
    if not devices:
        raise ConfigError("No devices configured. Add at least one WLED device.")

    group = (raw.get("multicast_group") or DEFAULT_GROUP).strip()
    group_address = _ipv4(group)
    if not group_address or not group_address.is_multicast:
        raise ConfigError(f"multicast_group {group} is not an IPv4 multicast address.")

    listen_ip = (raw.get("listen_ip") or "").strip()
    if listen_ip and not _ipv4(listen_ip):
        raise ConfigError(f"listen_ip {listen_ip} is not an IPv4 address.")

    return Config(
        tuple(dict.fromkeys(devices)), group, listen_ip, raw.get("log_level") or "info"
    )


def resolve(host: str) -> str | None:
    """Return the IPv4 address for host, or None if there is no usable one."""
    if _ipv4(host):
        return host
    try:
        answers = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_DGRAM)
    except (OSError, UnicodeError):
        return None
    address = answers[0][4][0]
    return address if _is_unicast(ipaddress.IPv4Address(address)) else None


class PortActivity:
    """Logs when packets on a port start, stop, or never arrive."""

    def __init__(self, port: int, now: float) -> None:
        self.port = port
        self.started = now
        self.last_packet: float | None = None
        self.active = False
        self.hinted = False

    def packet(self, source: str, now: float) -> None:
        self.last_packet = now
        if not self.active:
            self.active = True
            log.info("Port %d: receiving audio sync packets from %s", self.port, source)

    def check(self, now: float) -> None:
        if self.last_packet is None:
            if not self.hinted and now - self.started >= FIRST_PACKET_HINT_SECONDS:
                self.hinted = True
                log.info(
                    "Port %d: No audio sync packets received yet. This is normal while no "
                    "music plays. If music is playing, see the Documentation tab.",
                    self.port,
                )
        elif self.active and now - self.last_packet >= IDLE_SECONDS:
            self.active = False
            log.info("Port %d: audio sync packets stopped", self.port)


def open_receiver(group: str, port: int, listen_ip: str) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Binding to the group keeps unicast traffic on the same port out (not possible on Windows).
        sock.bind(("" if sys.platform == "win32" else group, port))
        # 0.0.0.0 lets the kernel pick the interface by route, the same way it does for a sender.
        membership = socket.inet_aton(group) + socket.inet_aton(listen_ip or "0.0.0.0")
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise
    return sock


class Relay:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.addresses: dict[Device, str] = {}
        self.unresolved: set[Device] = set()
        self.unreachable: set[Device] = set()
        self.selector = selectors.DefaultSelector()
        self.sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sender.setblocking(False)
        try:
            for port in sorted({device.port for device in config.devices}):
                sock = open_receiver(config.group, port, config.listen_ip)
                activity = PortActivity(port, time.monotonic())
                self.selector.register(sock, selectors.EVENT_READ, activity)
        except OSError:
            self.close()
            raise
        self.refresh_addresses()

    def close(self) -> None:
        for key in list(self.selector.get_map().values()):
            key.fileobj.close()
        self.selector.close()
        self.sender.close()

    def refresh_addresses(self) -> None:
        for device in self.config.devices:
            address = resolve(device.host)
            if address:
                self.addresses[device] = address
                self.unresolved.discard(device)
            elif device not in self.unresolved:
                self.unresolved.add(device)
                log.warning("Cannot resolve %s, will keep trying", device.host)

    def forward(self, payload: bytes, port: int) -> None:
        for device in self.config.devices:
            address = self.addresses.get(device)
            if device.port != port or not address:
                continue
            try:
                self.sender.sendto(payload, (address, port))
            except OSError as error:
                if device not in self.unreachable:
                    self.unreachable.add(device)
                    log.warning("Cannot send to %s: %s", device, error)
            else:
                if device in self.unreachable:
                    self.unreachable.discard(device)
                    log.info("Sending to %s works again", device)

    def step(self, timeout: float) -> None:
        for key, _ in self.selector.select(timeout):
            try:
                payload, source = key.fileobj.recvfrom(MAX_DATAGRAM)
            except OSError as error:
                log.debug("Receive failed: %s", error)
                continue
            key.data.packet(source[0], time.monotonic())
            self.forward(payload, key.data.port)
        for key in self.selector.get_map().values():
            key.data.check(time.monotonic())

    def run(self) -> None:
        if any(not _ipv4(device.host) for device in self.config.devices):
            # Lookups can block for seconds, so they must not run between packets.
            threading.Thread(target=self._refresh_forever, daemon=True).start()
        while True:
            self.step(timeout=1)

    def _refresh_forever(self) -> None:
        while True:
            time.sleep(DNS_REFRESH_SECONDS)
            self.refresh_addresses()


def main(path: Path = OPTIONS_PATH) -> int:
    try:
        config = parse_options(json.loads(path.read_text(encoding="utf-8")))
    except ConfigError as error:
        log.error("Invalid configuration: %s", error)
        return 1
    log.setLevel(config.log_level.upper())
    try:
        relay = Relay(config)
    except OSError as error:
        log.error(
            "Cannot listen on %s (listen_ip: %s): %s",
            config.group,
            config.listen_ip or "automatic",
            error,
        )
        return 1
    for device in config.devices:
        log.info("Relaying %s:%d -> %s", config.group, device.port, device)
    relay.run()
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        stream=sys.stdout, format="%(asctime)s %(levelname)s: %(message)s", datefmt="%H:%M:%S"
    )
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    sys.exit(main())
