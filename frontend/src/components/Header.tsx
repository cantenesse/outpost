import { useEffect, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { getPihole, INTEGRATIONS_CHANGED } from "../api";
import { DiscordUnreachable } from "./DiscordUnreachable";
import { Logo } from "./Logo";
import { MonitorStatus } from "./MonitorStatus";

type Props = { onSignOut: () => void; monitorRefresh?: number };

const linkClass = ({ isActive }: { isActive: boolean }) => (isActive ? "on" : "");

/** Pages both modules share: the header stays in the module it was in. */
const SHARED = ["/activity", "/settings"];

/** The app header. Once the WAN module is on, the module label is a menu (PRD-0007 R1, R2).
 * Under it, a notice while Discord cannot be reached (PRD-0002 R50). */
export function Header({ onSignOut, monitorRefresh = 0 }: Props) {
  const [unreachableSince, setUnreachableSince] = useState<string | null>(null);
  const [pihole, setPihole] = useState(false);
  const [wanOn, setWanOn] = useState(false);
  const [newDevices, setNewDevices] = useState(0);
  const [saves, setSaves] = useState(0);
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [inWan, setInWan] = useState(false);

  useEffect(() => {
    if (!SHARED.includes(pathname)) setInWan(pathname === "/wan");
  }, [pathname]);

  useEffect(() => {
    let live = true;
    const load = () =>
      getPihole()
        .then((read) => live && setPihole(read.enabled))
        .catch(() => {});
    void load();
    const changed = () => {
      void load();
      setSaves((n) => n + 1);
    };
    window.addEventListener(INTEGRATIONS_CHANGED, changed);
    return () => {
      live = false;
      window.removeEventListener(INTEGRATIONS_CHANGED, changed);
    };
  }, []);

  const wan = wanOn && inWan;
  const waiting = newDevices > 0;

  return (
    <>
      <header className="top">
        <span className="brand">
          <Logo size={26} />
          Outpost
        </span>
        {wanOn ? (
          <label className="module">
            Module:{" "}
            <select
              value={wan ? "wan" : "network"}
              onChange={(event) => void navigate(event.target.value === "wan" ? "/wan" : "/")}
            >
              <option value="network">Network</option>
              <option value="wan">WAN</option>
            </select>
          </label>
        ) : (
          <span className="module">
            Module: <b>Network</b>
          </span>
        )}
        <nav className="main" aria-label={wan ? "WAN" : "Network"}>
          <NavLink to={wan ? "/wan" : "/"} end className={linkClass}>
            Overview
          </NavLink>
          {!wan && (
            <>
              {/* Review is a part of Devices (PRD-0007 R19), at an address of its own. */}
              <Link
                to="/devices"
                className={`${/^\/(devices|review)/.test(pathname) ? "on" : ""}${waiting ? " waiting" : ""}`.trim()}
                aria-label={waiting ? `Devices, ${newDevices} new to review` : undefined}
              >
                Devices{waiting && ` (${newDevices})`}
              </Link>
              <NavLink to="/chat" className={linkClass}>
                Chat
              </NavLink>
            </>
          )}
          <NavLink to="/activity" className={linkClass}>
            Activity
          </NavLink>
          {pihole && !wan && (
            <NavLink to="/pihole" className={linkClass}>
              Pi-hole
            </NavLink>
          )}
          <NavLink to="/settings" className={linkClass}>
            Settings
          </NavLink>
        </nav>
        <span className="header-end">
          <MonitorStatus
            refresh={monitorRefresh + saves}
            onStatus={(status) => {
              setUnreachableSince(status.discordUnreachableSince);
              setNewDevices(status.newDevices);
              setWanOn(status.wan);
            }}
          />
          <button type="button" onClick={onSignOut}>
            Sign out
          </button>
        </span>
      </header>
      {unreachableSince !== null && (
        <div className="under-header">
          <DiscordUnreachable since={unreachableSince} />
        </div>
      )}
    </>
  );
}
