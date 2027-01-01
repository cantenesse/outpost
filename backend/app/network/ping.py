"""Pings for the WAN module (PRD-0007): a few to each address at once, with the system `ping`.

`ping` needs a raw socket, which its file capability gives it (see `Dockerfile`)."""

import re
import subprocess
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

COUNT = 5
TIMEOUT_SECONDS = 15

_COUNTS = re.compile(r"(\d+) packets transmitted, (\d+) (?:packets )?received")
_TIMES = re.compile(r"min/avg/max(?:/mdev)? = [\d.]+/([\d.]+)/")
# No way there at all: as silent as no answer.
_NO_WAY = ("unreachable", "No route to host")


class PingError(Exception):
    """`ping` itself could not run, which says nothing about the connection."""


@dataclass(frozen=True)
class Answer:
    address: str
    sent: int
    lost: int
    # The average over those answered; None when none was.
    ms: float | None


type Run = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


def _run(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        env={"LC_ALL": "C", "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"},
    )


def ping(address: str, run: Run = _run) -> Answer:
    argv = ["ping", "-n", "-q", "-c", str(COUNT), "-i", "0.2", "-W", "1", address]
    try:
        done = run(argv)
    except (OSError, subprocess.SubprocessError) as error:
        raise PingError("Ping could not be run") from error
    counts, times = _COUNTS.search(done.stdout), _TIMES.search(done.stdout)
    if counts is None or int(counts[1]) == 0:
        if any(words in done.stderr for words in _NO_WAY):
            return Answer(address, COUNT, COUNT, None)
        raise PingError("Ping could not be run")
    sent, received = int(counts[1]), min(int(counts[1]), int(counts[2]))
    return Answer(address, sent, sent - received, float(times[1]) if times and received else None)


def ping_all(addresses: Sequence[str]) -> list[Answer]:
    with ThreadPoolExecutor(max_workers=max(1, len(addresses))) as pool:
        return list(pool.map(ping, addresses))
