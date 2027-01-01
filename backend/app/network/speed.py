"""The speed test (PRD-0007 R5): how fast this machine can download from and upload to
Cloudflare's speed test service.

Ookla's program may not be passed on, so it cannot ship with Outpost. Several connections run
at once for a fixed time, and the start, while they get up to speed, is not counted. Plain
`http.client` keeps the work per byte low enough to fill a 1 Gbps line."""

import http.client
import os
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

HOST = "speed.cloudflare.com"
CONNECTIONS = 6
WARM_UP_SECONDS = 1.5
MEASURE_SECONDS = 5.0
# Cloudflare answers 403 to a download of 100 MB, and accepts 50 MB. Each connection asks
# again until the time is up.
DOWN_BYTES = 50_000_000
UP_BYTES = 25_000_000
CHUNK = 256 * 1024
TIMEOUT_SECONDS = 10


class SpeedError(Exception):
    pass


@dataclass(frozen=True)
class Speed:
    down_mbps: float
    up_mbps: float


type Connect = Callable[[], http.client.HTTPConnection]


def _connect() -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(
        HOST, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context()
    )


class _Meter:
    """Bytes moved by every connection, and when to stop."""

    def __init__(self) -> None:
        self.counts = [0] * CONNECTIONS
        self.stop = threading.Event()
        self.problems: list[str] = []


def _check(status: int) -> None:
    if status == 429:
        raise SpeedError("Cloudflare says there were too many speed tests")
    if status != 200:
        raise SpeedError(f"Cloudflare answered {status}")


def _download(connection: http.client.HTTPConnection, meter: _Meter, me: int) -> None:
    buffer = memoryview(bytearray(CHUNK))
    while not meter.stop.is_set():
        connection.request("GET", f"/__down?bytes={DOWN_BYTES}", headers={"User-Agent": "Outpost"})
        reply = connection.getresponse()
        _check(reply.status)
        while not meter.stop.is_set() and (got := reply.readinto(buffer)):
            meter.counts[me] += got


def _upload(connection: http.client.HTTPConnection, meter: _Meter, me: int) -> None:
    chunk = os.urandom(CHUNK)
    while not meter.stop.is_set():
        connection.putrequest("POST", "/__up")
        connection.putheader("User-Agent", "Outpost")
        connection.putheader("Content-Type", "application/octet-stream")
        connection.putheader("Content-Length", str(UP_BYTES))
        connection.endheaders()
        left = UP_BYTES
        while left and not meter.stop.is_set():
            part = chunk[:left] if left < CHUNK else chunk
            connection.send(part)
            left -= len(part)
            meter.counts[me] += len(part)
        if left:
            return
        reply = connection.getresponse()
        reply.read()
        _check(reply.status)


type _Work = Callable[[http.client.HTTPConnection, _Meter, int], None]


def _measure(work: _Work, connect: Connect, warm_up: float, measure: float) -> float:
    meter = _Meter()

    def run(me: int) -> None:
        connection = None
        try:
            connection = connect()
            work(connection, meter, me)
        except SpeedError as error:
            meter.problems.append(str(error))
        except OSError, http.client.HTTPException:
            if not meter.stop.is_set():
                meter.problems.append("The connection to Cloudflare failed")
        finally:
            if connection is not None:
                connection.close()

    threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(CONNECTIONS)]
    for thread in threads:
        thread.start()
    time.sleep(warm_up)
    began, before = time.perf_counter(), sum(meter.counts)
    time.sleep(measure)
    took, moved = time.perf_counter() - began, sum(meter.counts) - before
    meter.stop.set()
    for thread in threads:
        thread.join(TIMEOUT_SECONDS)
    # A connection lost on the way makes the figure too low to keep.
    if meter.problems:
        raise SpeedError(meter.problems[0])
    if moved <= 0:
        raise SpeedError("Nothing was transferred")
    return moved * 8 / took / 1_000_000


def measure_speed(
    connect: Connect = _connect, warm_up: float = WARM_UP_SECONDS, measure: float = MEASURE_SECONDS
) -> Speed:
    return Speed(
        down_mbps=_measure(_download, connect, warm_up, measure),
        up_mbps=_measure(_upload, connect, warm_up, measure),
    )
