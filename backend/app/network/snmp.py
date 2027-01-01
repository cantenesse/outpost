"""The router's own figures over SNMP version 2c (PRD-0007 R4, R9), read with net-snmp's tools.

Traffic comes from the 64-bit counters: the 32-bit ones roll over every 34 seconds at 1 Gbps.
The community goes to the tools in a private file, never on the command line, where anyone on
the machine could read it."""

import re
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

TIMEOUT_SECONDS = 15
# What can stand in the file without being read as something else.
COMMUNITY = re.compile(r"[^\s\"'\\#\x00-\x1f\x7f]+")

PORT_NAMES = ".1.3.6.1.2.1.31.1.1.1.1"
# The machine's uptime, and that of its SNMP service for a router that lacks the first.
UPTIMES = (".1.3.6.1.2.1.25.1.1.0", ".1.3.6.1.2.1.1.3.0")
RECEIVED, SENT = ".1.3.6.1.2.1.31.1.1.1.6", ".1.3.6.1.2.1.31.1.1.1.10"
ERRORS = (".1.3.6.1.2.1.2.2.1.14", ".1.3.6.1.2.1.2.2.1.20")
# Each processor's load over the last minute, in percent.
CPU_LOADS = ".1.3.6.1.2.1.25.3.3.1.2"
# For a router without those: ticks spent idle, and how many processors there are.
CPU_IDLE, CPU_COUNT = ".1.3.6.1.4.1.2021.11.53.0", ".1.3.6.1.4.1.2021.11.67.0"
# In all, free, and lent to buffers and the cache, which are as good as free.
MEMORY = tuple(f".1.3.6.1.4.1.2021.4.{n}.0" for n in (5, 6, 14, 15))
# Ports that are not ones: the router talking to itself.
INSIDE = re.compile(r"(lo|itf|imq|ifb|dummy|gre|gretap|sit|tunl|ip6tnl|docker|veth)\d*")
PORTS_MAX = 24
# Few enough for one reply each.
OIDS_AT_ONCE = 20


class SnmpError(Exception):
    """The router could not be read. The message never holds the community."""


@dataclass(frozen=True)
class RouterRead:
    uptime_seconds: float | None
    # Bytes since the router started.
    received: int
    sent: int
    errors: int
    # Percent in use; None when the router does not say.
    cpu: float | None = None
    memory: float | None = None
    # Idle ticks and processors, to work the CPU out from two reads.
    idle: tuple[int, int] | None = None
    # Each port's bytes received and sent since the router started.
    ports: dict[str, tuple[int, int]] = field(default_factory=dict)


# Called with the command and the folder that holds its settings file.
type Run = Callable[[Sequence[str], str], subprocess.CompletedProcess[str]]


def _run(argv: Sequence[str], folder: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        env={
            "LC_ALL": "C",
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "SNMPCONFPATH": folder,
            "SNMP_PERSISTENT_DIR": folder,
            "MIBS": "",
        },
    )


def _ask(run: Run, folder: str, tool: str, address: str, oids: Sequence[str]) -> dict[str, str]:
    where = f"udp6:[{address}]" if ":" in address else address
    try:
        done = run([tool, "-v2c", "-r1", "-t3", "-OqntUe", where, *oids], folder)
    except (OSError, subprocess.SubprocessError) as error:
        raise SnmpError("The router could not be asked") from error
    if done.returncode != 0:
        if "Timeout" in done.stderr:
            raise SnmpError("The router did not answer. Check its address and the community")
        raise SnmpError("The router could not be read over SNMP")
    found = {}
    for line in done.stdout.splitlines():
        oid, _, value = line.partition(" ")
        if oid.startswith(".") and not value.startswith("No "):
            found[oid] = value.strip().strip('"')
    return found


def read_router(address: str, community: str, port: str, run: Run = _run) -> RouterRead:
    if not COMMUNITY.fullmatch(community):
        raise SnmpError("The community cannot be used")
    with tempfile.TemporaryDirectory(prefix="snmp-") as folder:
        settings = Path(folder, "snmp.conf")
        settings.touch(mode=0o600)
        settings.write_text(f"defCommunity {community}\n")
        names = _ask(run, folder, "snmpwalk", address, [PORT_NAMES])
        index = next((oid.rpartition(".")[2] for oid, n in names.items() if n == port), None)
        if index is None:
            known = ", ".join(list(names.values())[:12]) or "none"
            raise SnmpError(f"The router has no port named {port}. Its ports: {known}")
        oids = [f"{oid}.{index}" for oid in (RECEIVED, SENT, *ERRORS)]
        shown = [
            (name, oid.rpartition(".")[2])
            for oid, name in names.items()
            if not INSIDE.fullmatch(name)
        ][:PORTS_MAX]
        wanted = [*UPTIMES, *oids, CPU_IDLE, CPU_COUNT, *MEMORY]
        wanted += [f"{oid}.{i}" for _, i in shown for oid in (RECEIVED, SENT) if i != index]
        found: dict[str, str] = {}
        for i in range(0, len(wanted), OIDS_AT_ONCE):
            found |= _ask(run, folder, "snmpget", address, wanted[i : i + OIDS_AT_ONCE])
        loads = _ask(run, folder, "snmpwalk", address, [CPU_LOADS])
    try:
        received, sent = (int(found[oid]) for oid in oids[:2])
        errors = sum(int(found.get(oid, 0)) for oid in oids[2:])
        ticks = next((int(found[oid]) for oid in UPTIMES if oid in found), None)
        ports = {
            name: (int(found[f"{RECEIVED}.{i}"]), int(found[f"{SENT}.{i}"]))
            for name, i in shown
            if f"{RECEIVED}.{i}" in found and f"{SENT}.{i}" in found
        }
        cpu = sum(int(v) for v in loads.values()) / len(loads) if loads else None
        idle = None
        if CPU_IDLE in found and int(found.get(CPU_COUNT, 0)) > 0:
            idle = (int(found[CPU_IDLE]), int(found[CPU_COUNT]))
        memory = None
        if all(oid in found for oid in MEMORY[:2]) and (total := int(found[MEMORY[0]])) > 0:
            free = sum(int(found.get(oid, 0)) for oid in MEMORY[1:])
            memory = 100 * max(0, total - free) / total
    except KeyError as error:
        raise SnmpError(f"The router has no 64-bit counters for {port}") from error
    except ValueError as error:
        raise SnmpError("The router's answer was not understood") from error
    return RouterRead(
        None if ticks is None else ticks / 100,
        received,
        sent,
        errors,
        cpu=cpu,
        memory=memory,
        idle=idle,
        ports=ports,
    )
