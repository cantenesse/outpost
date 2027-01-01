"""Read Pi-hole 6's API (PRD-0005): totals, history and the top lists.

One session is kept and reused, since Pi-hole allows only a few at once. Redirects are not
followed, so the password only goes to the address it was saved for. Errors never hold the
password or anything that was looked up (R2, R9).
"""

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5.0
TOP = 10


class PiholeError(Exception):
    """Pi-hole could not be read; the text says why, for Settings and the page."""


class Pihole:
    def __init__(
        self,
        url: str,
        password: str,
        verify_tls: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.client = httpx.Client(
            base_url=f"{url}/api/",
            verify=verify_tls,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            transport=transport,
        )
        self.password = password
        self.sid: str | None = None

    def read(self) -> dict[str, Any]:
        """The figures for the last 24 hours, in the form they are stored in."""
        try:
            summary = self._get("stats/summary")
            history = self._get("history")["history"]
            clients = self._get("stats/top_clients", count=TOP)["clients"]
            looked_up = self._get("stats/top_domains", count=TOP)["domains"]
            blocked = self._get("stats/top_domains", count=TOP, blocked="true")["domains"]
            queries, replies = summary["queries"], summary["queries"]["replies"]
            return {
                "totals": {
                    "lookups": int(queries["total"]),
                    "blocked": int(queries["blocked"]),
                    "percent_blocked": float(queries["percent_blocked"]),
                    "unique_domains": int(queries["unique_domains"]),
                    "active_clients": int(summary["clients"]["active"]),
                    "blocklist": int(summary["gravity"]["domains_being_blocked"]),
                    "failed": int(replies["SERVFAIL"]) + int(replies["REFUSED"]),
                },
                "history": [
                    {
                        "at": datetime.fromtimestamp(step["timestamp"], UTC).isoformat(),
                        "lookups": int(step["total"]),
                        "blocked": int(step["blocked"]),
                        "cached": int(step["cached"]),
                        "forwarded": int(step["forwarded"]),
                    }
                    for step in history
                ],
                "clients": [{"ip": str(c["ip"]), "lookups": int(c["count"])} for c in clients],
                "looked_up": _domains(looked_up),
                "blocked": _domains(blocked),
            }
        except httpx.TimeoutException as error:
            raise PiholeError("Pi-hole did not answer in time") from error
        except httpx.HTTPError as error:
            raise PiholeError("Pi-hole could not be reached") from error
        except (KeyError, TypeError, ValueError) as error:
            raise PiholeError("The answer was not what Pi-hole 6 sends") from error

    def close(self) -> None:
        """Sign out, so the session does not take up a place on Pi-hole."""
        if self.sid is not None:
            try:
                self.client.delete("auth", headers={"X-FTL-SID": self.sid})
            except httpx.HTTPError:
                log.info("could not sign out of Pi-hole")
        self.sid = None
        self.client.close()

    def _get(self, path: str, **params: object) -> Any:
        fresh = self.sid is None
        if fresh:
            self._sign_in()
        response = self._ask(path, params)
        if response.status_code == 401 and not fresh:
            # The session ran out.
            self._sign_in()
            response = self._ask(path, params)
        if response.status_code != 200:
            raise PiholeError(f"Pi-hole answered {response.status_code}")
        return response.json()

    def _ask(self, path: str, params: dict[str, Any]) -> httpx.Response:
        # A server with no password set gives no session, and needs none.
        headers = {"X-FTL-SID": self.sid} if self.sid else {}
        return self.client.get(path, params=params, headers=headers)

    def _sign_in(self) -> None:
        self.sid = None
        response = self.client.post("auth", json={"password": self.password})
        if response.status_code == 429:
            raise PiholeError("Pi-hole refused to sign in: too many attempts or sessions")
        if response.status_code in (400, 401):
            raise PiholeError("Pi-hole did not accept the password")
        if response.status_code != 200:
            raise PiholeError(f"Pi-hole answered {response.status_code} to the sign-in")
        session = response.json()["session"]
        if not session["valid"]:
            raise PiholeError("Pi-hole did not accept the password")
        self.sid = session["sid"]


def _domains(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"domain": str(r["domain"]), "count": int(r["count"])} for r in rows]
