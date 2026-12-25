"""Finding devices: one ARP sweep of the confirmed range per check, then a second, short scan
of the known devices the sweep missed.

Some healthy devices miss the burst of broadcasts a whole-range sweep sends but answer when
asked in a small group (okf/learnings/a-full-sweep-misses-healthy-devices.md).

ARP is answered by everything that wants to talk on the LAN, including devices that drop
ping (R8), and it sends nothing else to a device (R33). Maker comes from the OUI file that
`arp-scan` ships; the reported name is a reverse DNS lookup against the router (plan Q5).
"""

import json
import logging
import re
import secrets
import socket
import struct
import subprocess
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

ARP_SCAN_TIMEOUT_SECONDS = 50
DNS_TIMEOUT_SECONDS = 1.0
NAME_LOOKUP_WORKERS = 32
MAC_PATTERN = re.compile(r"([0-9a-f]{2}:){5}[0-9a-f]{2}")
UNKNOWN_VENDORS = frozenset({"", "(Unknown)", "(Unknown: locally administered)"})


@dataclass(frozen=True)
class Host:
    """One hardware address that answered ARP in a check."""

    hardware_address: str
    ip_address: IPv4Address
    maker: str | None = None
    reported_name: str | None = None

    @property
    def is_private(self) -> bool:
        return is_private_address(self.hardware_address)


@dataclass(frozen=True)
class ScanResult:
    # False when the router did not answer: the check is No data, not a list of absences.
    gateway_answered: bool
    hosts: list[Host] = field(default_factory=list)


class Scanner(Protocol):
    def scan(self, network: IPv4Network, known: Mapping[str, IPv4Address]) -> ScanResult:
        """`known` maps the hardware address of each recently seen device to its last IP."""
        ...


def normalize_mac(value: str) -> str:
    """`A4-CF-12-4F-2A-90` or `a4:cf:12:4f:2a:90` → `a4:cf:12:4f:2a:90`."""
    normalized = value.strip().lower().replace("-", ":")
    if not MAC_PATTERN.fullmatch(normalized):
        raise ValueError(f"Not a hardware address: {value!r}")
    return normalized


def is_private_address(hardware_address: str) -> bool:
    """A private (made-up) address has the locally-administered bit of the first octet set."""
    return bool(int(normalize_mac(hardware_address)[:2], 16) & 0x02)


# --- The monitor's own network -------------------------------------------------------------


@dataclass(frozen=True)
class HostNetwork:
    interface: str
    network: IPv4Network | None
    gateway: IPv4Address | None


def _route_address(hex_le: str) -> IPv4Address:
    return IPv4Address(int(hex_le, 16).to_bytes(4, "little"))


def read_host_network(route_table: str) -> HostNetwork | None:
    """Interface, directly connected range and gateway of the default route.

    Reads the text of `/proc/net/route`, where addresses are little-endian hex.
    """
    rows = [line.split() for line in route_table.splitlines()[1:] if line.strip()]
    rows = [row for row in rows if len(row) >= 8]
    default = next(
        (r for r in rows if r[1] == "00000000" and r[7] == "00000000" and int(r[3], 16) & 0x2),
        None,
    )
    if default is None:
        return None
    interface = default[0]
    gateway = _route_address(default[2])
    network = None
    for row in rows:
        if row[0] != interface or row[2] != "00000000" or row[7] == "00000000":
            continue
        mask = _route_address(row[7])
        network = IPv4Network(f"{_route_address(row[1])}/{mask}", strict=False)
        if gateway in network:
            break
    return HostNetwork(interface=interface, network=network, gateway=gateway)


# --- Reverse DNS against the router ---------------------------------------------------------


def _ptr_query(ip: IPv4Address, query_id: int) -> bytes:
    name = ".".join(reversed(str(ip).split("."))) + ".in-addr.arpa"
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    header = struct.pack("!HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    return header + qname + struct.pack("!HH", 12, 1)


def _read_name(message: bytes, offset: int) -> tuple[str, int]:
    """A possibly compressed domain name at `offset`; returns it and the offset after it."""
    labels: list[str] = []
    end = None
    for _ in range(128):
        length = message[offset]
        if length & 0xC0 == 0xC0:
            if end is None:
                end = offset + 2
            offset = ((length & 0x3F) << 8) | message[offset + 1]
            continue
        if length == 0:
            return ".".join(labels), end if end is not None else offset + 1
        labels.append(message[offset + 1 : offset + 1 + length].decode("utf-8", "replace"))
        offset += 1 + length
    raise ValueError("DNS name too long")


def parse_ptr_response(message: bytes, query_id: int) -> str | None:
    """The first PTR answer, without the trailing dot, or None."""
    try:
        rid, flags, qdcount, ancount, _, _ = struct.unpack("!HHHHHH", message[:12])
        if rid != query_id or flags & 0x000F != 0:
            return None
        offset = 12
        for _ in range(qdcount):
            _, offset = _read_name(message, offset)
            offset += 4
        for _ in range(ancount):
            _, offset = _read_name(message, offset)
            rtype, _, _, rdlength = struct.unpack("!HHIH", message[offset : offset + 10])
            offset += 10
            if rtype == 12:
                name, _ = _read_name(message, offset)
                return name.rstrip(".") or None
            offset += rdlength
    except struct.error, IndexError, ValueError:
        return None
    return None


def reverse_lookup(
    ip: IPv4Address, server: IPv4Address, timeout: float = DNS_TIMEOUT_SECONDS
) -> str | None:
    """Ask the router's DNS server for the name it holds for `ip`."""
    query_id = secrets.randbits(16)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.sendto(_ptr_query(ip, query_id), (str(server), 53))
            message, _ = sock.recvfrom(4096)
        except OSError:
            return None
    return parse_ptr_response(message, query_id)


# --- arp-scan --------------------------------------------------------------------------------

type Runner = Callable[[Sequence[str]], str]
type Resolver = Callable[[IPv4Address], str | None]


def run_command(argv: Sequence[str]) -> str:
    return subprocess.run(
        list(argv), check=True, capture_output=True, text=True, timeout=ARP_SCAN_TIMEOUT_SECONDS
    ).stdout


def parse_arp_scan(output: str) -> list[Host]:
    """Lines of `ip<TAB>mac<TAB>vendor`. Anything else (headers, blanks) is skipped."""
    hosts: dict[str, Host] = {}
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        try:
            ip = IPv4Address(parts[0].strip())
            mac = normalize_mac(parts[1])
        except ValueError:
            continue
        vendor = parts[2].strip() if len(parts) > 2 else ""
        maker = None if vendor in UNKNOWN_VENDORS else vendor
        hosts.setdefault(mac, Host(hardware_address=mac, ip_address=ip, maker=maker))
    return list(hosts.values())


class ArpScanner:
    def __init__(
        self,
        interface: str | None,
        gateway: IPv4Address | None,
        run: Runner = run_command,
        resolve: Resolver | None = None,
    ) -> None:
        self.interface = interface
        self.gateway = gateway
        self.run = run
        if resolve is None and gateway is not None:
            router = gateway
            resolve = lambda ip: reverse_lookup(ip, router)  # noqa: E731
        self.resolve = resolve

    def command(self, targets: Sequence[IPv4Network | IPv4Address]) -> list[str]:
        # The targets are parsed types, so nothing but a CIDR or an IP reaches the argument list.
        interface = [f"--interface={self.interface}"] if self.interface else []
        return [
            "arp-scan",
            *interface,
            "--plain",
            "--ignoredups",
            "--retry=2",
            "--format=${ip}\t${mac}\t${vendor}",
            *(str(target) for target in targets),
        ]

    def scan(self, network: IPv4Network, known: Mapping[str, IPv4Address]) -> ScanResult:
        try:
            output = self.run(self.command([network]))
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("arp-scan failed: %s", error)
            return ScanResult(gateway_answered=False)
        found = parse_arp_scan(output)
        hosts = self._with_names(found + self._ask_missed(network, known, found))
        if self.gateway is None:
            answered = bool(hosts)
        else:
            answered = any(h.ip_address == self.gateway for h in hosts)
        return ScanResult(gateway_answered=answered, hosts=hosts)

    def _ask_missed(
        self, network: IPv4Network, known: Mapping[str, IPv4Address], found: list[Host]
    ) -> list[Host]:
        """Ask the known devices the sweep missed once more. A failure keeps the sweep."""
        seen = {h.hardware_address for h in found}
        missed = sorted({ip for mac, ip in known.items() if mac not in seen and ip in network})
        if not missed:
            return []
        try:
            output = self.run(self.command(missed))
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("second arp-scan failed: %s", error)
            return []
        return [h for h in parse_arp_scan(output) if h.hardware_address not in seen]

    def _with_names(self, hosts: list[Host]) -> list[Host]:
        resolve = self.resolve
        if resolve is None or not hosts:
            return hosts
        with ThreadPoolExecutor(max_workers=NAME_LOOKUP_WORKERS) as pool:
            names = list(pool.map(resolve, [h.ip_address for h in hosts]))
        return [
            Host(h.hardware_address, h.ip_address, h.maker, name)
            for h, name in zip(hosts, names, strict=True)
        ]


# --- Development ------------------------------------------------------------------------------


class FakeScanner:
    """Reads the network from a JSON file each check, so editing it simulates changes.

    `{"gateway": "192.168.1.1", "devices": [{"hardware_address", "ip_address", "maker",
    "reported_name", "answers"}]}`. Devices with `"answers": false` are absent.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def scan(self, network: IPv4Network, known: Mapping[str, IPv4Address]) -> ScanResult:
        data = json.loads(self.path.read_text())
        gateway = IPv4Address(data["gateway"])
        hosts = [
            Host(
                hardware_address=normalize_mac(d["hardware_address"]),
                ip_address=IPv4Address(d["ip_address"]),
                maker=d.get("maker"),
                reported_name=d.get("reported_name"),
            )
            for d in data["devices"]
            if d.get("answers", True) and IPv4Address(d["ip_address"]) in network
        ]
        answered = any(h.ip_address == gateway for h in hosts)
        return ScanResult(gateway_answered=answered, hosts=hosts)
