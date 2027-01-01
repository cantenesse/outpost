"""Read Telegraf's readings from InfluxDB 2 (PRD-0006). Only queries are sent, so a
read-only token is enough. Redirects are not followed, so the token only goes to the address
it was saved for, and errors never hold it (R2)."""

import csv
import io
import json
from datetime import datetime
from typing import Any

import httpx

TIMEOUT_SECONDS = 10.0
# Range name to the step readings are averaged over.
WINDOWS = {"1h": "1m", "6h": "2m", "24h": "10m", "7d": "1h"}


class InfluxError(Exception):
    """InfluxDB could not be read; the text says why."""


class Influx:
    def __init__(
        self,
        url: str,
        token: str,
        org: str,
        bucket: str,
        host: str,
        interface: str,
        verify_tls: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.client = httpx.Client(
            base_url=url,
            verify=verify_tls,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            headers={"Authorization": f"Token {token}"},
            transport=transport,
        )
        self.org, self.bucket, self.host, self.interface = org, bucket, host, interface

    def close(self) -> None:
        self.client.close()

    def current(self) -> dict[str, Any]:
        """The latest CPU, memory and disk use and uptime, and when the machine last sent
        one. Every value is null when there is nothing from the last day."""
        rows = self._query(
            "24h",
            '(r._measurement == "cpu" and r._field == "usage_idle" and r.cpu == "cpu-total")'
            ' or (r._measurement == "mem" and r._field == "used_percent")'
            ' or (r._measurement == "disk" and r._field == "used_percent" and r.path == "/")'
            ' or (r._measurement == "system" and r._field == "uptime")',
            "|> last()",
        )
        values = {row["_measurement"]: float(row["_value"]) for row in rows}
        cpu = values.get("cpu")
        return {
            "cpu": None if cpu is None else 100 - cpu,
            "memory": values.get("mem"),
            "disk": values.get("disk"),
            "uptime": values.get("system"),
            "at": max((_time(row) for row in rows), default=None),
        }

    def history(self, span: str) -> dict[str, list[dict[str, Any]]]:
        """CPU and memory use, and network bytes a second, in steps over `span`."""
        window = WINDOWS[span]
        use = self._query(
            span,
            '(r._measurement == "cpu" and r._field == "usage_idle" and r.cpu == "cpu-total")'
            ' or (r._measurement == "mem" and r._field == "used_percent")',
            f"|> aggregateWindow(every: {window}, fn: mean, createEmpty: false)",
        )
        net = self._query(
            span,
            'r._measurement == "net" and (r._field == "bytes_recv" or r._field == "bytes_sent")'
            f" and r.interface == {json.dumps(self.interface)}",
            f"|> aggregateWindow(every: {window}, fn: last, createEmpty: false)"
            " |> derivative(unit: 1s, nonNegative: true)",
        )
        return {
            "use": _pairs(use, "_measurement", {"cpu": "cpu", "mem": "memory"}),
            "net": _pairs(net, "_field", {"bytes_recv": "received", "bytes_sent": "sent"}),
        }

    def _query(self, span: str, keep: str, then: str) -> list[dict[str, str]]:
        flux = (
            f"from(bucket: {json.dumps(self.bucket)}) |> range(start: -{span})"
            f" |> filter(fn: (r) => r.host == {json.dumps(self.host)})"
            f" |> filter(fn: (r) => {keep}) {then}"
        )
        try:
            response = self.client.post(
                "/api/v2/query",
                params={"org": self.org},
                content=flux,
                headers={"Content-Type": "application/vnd.flux", "Accept": "application/csv"},
            )
        except httpx.TimeoutException as error:
            raise InfluxError("InfluxDB did not answer in time") from error
        except httpx.HTTPError as error:
            raise InfluxError("InfluxDB could not be reached") from error
        if response.status_code == 401:
            raise InfluxError("InfluxDB did not accept the token")
        if response.status_code == 404:
            raise InfluxError("InfluxDB has no such organization or bucket")
        if response.status_code != 200:
            raise InfluxError(f"InfluxDB answered {response.status_code}")
        return _rows(response.text)


def _rows(text: str) -> list[dict[str, str]]:
    """InfluxDB's CSV: blocks of a header and rows, with a blank line between blocks."""
    rows, header = [], None
    for line in csv.reader(io.StringIO(text)):
        if not line:
            header = None
        elif header is None:
            header = line
        else:
            rows.append(dict(zip(header, line, strict=False)))
    return rows


def _time(row: dict[str, str]) -> str:
    try:
        return datetime.fromisoformat(row["_time"]).isoformat()
    except (KeyError, ValueError) as error:
        raise InfluxError("The answer was not what InfluxDB 2 sends") from error


def _pairs(rows: list[dict[str, str]], by: str, names: dict[str, str]) -> list[dict[str, Any]]:
    """Two series matched on time; a time only one of them has is left out."""
    at: dict[str, dict[str, float]] = {}
    try:
        for row in rows:
            name, value = names[row[by]], float(row["_value"])
            if name == "cpu":
                value = 100 - value
            at.setdefault(_time(row), {})[name] = value
    except (KeyError, ValueError) as error:
        raise InfluxError("The answer was not what InfluxDB 2 sends") from error
    return [
        {"at": when, **values} for when, values in sorted(at.items()) if len(values) == len(names)
    ]
