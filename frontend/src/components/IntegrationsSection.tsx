import { type ReactNode, useEffect, useRef, useState } from "react";
import {
  type DnsConfig,
  type InfluxConfig,
  getIntegrations,
  type Integration,
  INTEGRATIONS_CHANGED,
  type Integrations,
  messageOf,
  type PiholeConfig,
  type RouterConfig,
  type UnifiConfig,
  type WanConfig,
} from "../api";
import { shortDate } from "../format";
import { usePoll } from "../usePoll";
import { IntegrationCard } from "./IntegrationCard";

type CardProps<C> = { integration: Integration<C>; onSaved: (all: Integrations) => void };

function Field(props: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  help?: string;
  type?: "text" | "number" | "password";
  placeholder?: string;
}) {
  return (
    <div className="field">
      <label htmlFor={props.id}>{props.label}</label>
      <input
        id={props.id}
        type={props.type ?? "text"}
        className="mono"
        value={props.value}
        placeholder={props.placeholder}
        autoComplete={props.type === "password" ? "new-password" : "off"}
        aria-describedby={props.help ? `${props.id}-help` : undefined}
        onChange={(event) => props.onChange(event.target.value)}
      />
      {props.help && (
        <span className="small muted" id={`${props.id}-help`}>
          {props.help}
        </span>
      )}
    </div>
  );
}

function DnsIntegration({ integration, onSaved }: CardProps<DnsConfig>) {
  const c = integration.config;
  const [server, setServer] = useState(c?.server ?? "");
  const [name, setName] = useState(c?.internet_name ?? "example.com");
  const [checks, setChecks] = useState(String(c?.failed_checks ?? 3));
  const [page, setPage] = useState(c?.page_url ?? "");
  const [backup, setBackup] = useState(c ? (c.backup_server ?? "") : "1.1.1.1");

  return (
    <IntegrationCard
      id="dns"
      title="DNS check"
      about="Asks your DNS server to look names up with every check, and alerts you when it stops. Works with a Pi-hole, a router or any other DNS server. In Discord, a failure mentions you as a Down alert does."
      integration={integration}
      onSaved={onSaved}
      body={() => ({
        config: {
          server: server.trim(),
          internet_name: name.trim(),
          failed_checks: /^\d+$/.test(checks.trim()) ? Number(checks) : checks,
          page_url: page.trim() || null,
          backup_server: backup.trim() || null,
        },
      })}
    >
      <Field id="dns-server" label="DNS server" value={server} onChange={setServer} placeholder="192.168.1.2" help="Its IP address." />
      <Field
        id="dns-checks"
        label="Alert after"
        type="number"
        value={checks}
        onChange={setChecks}
        help="Failed checks in a row."
      />
      <Field
        id="dns-page"
        label="Link to its own page (optional)"
        value={page}
        onChange={setPage}
        placeholder="http://192.168.1.2/admin"
      />
      <Field
        id="dns-name"
        label="Internet name to test"
        value={name}
        onChange={setName}
        help="Outpost looks up a new, made-up name under it each time, so the answer cannot be an old one."
      />
      <Field
        id="dns-backup"
        label="Backup DNS for alerts"
        value={backup}
        onChange={setBackup}
        help="Used only to find ntfy and Discord when your own DNS cannot. Leave it blank to never do that."
      />
    </IntegrationCard>
  );
}

function UnifiIntegration({ integration, onSaved }: CardProps<UnifiConfig>) {
  const c = integration.config;
  const [url, setUrl] = useState(c?.url ?? "");
  const [username, setUsername] = useState(c?.username ?? "");
  const [password, setPassword] = useState("");
  const [site, setSite] = useState(c?.site ?? "default");
  const [verify, setVerify] = useState(c?.verify_tls ?? true);

  return (
    <IntegrationCard
      id="unifi"
      title="UniFi"
      about="Shows which WiFi network each device is on, read from a self-hosted UniFi Network controller."
      integration={integration}
      onSaved={(all) => {
        setPassword("");
        onSaved(all);
      }}
      body={() => ({
        config: { url: url.trim(), username: username.trim(), site: site.trim(), verify_tls: verify },
        ...(password ? { password } : {}),
      })}
    >
      <Field id="unifi-url" label="Controller address" value={url} onChange={setUrl} placeholder="https://192.168.1.3:8443" />
      <Field
        id="unifi-user"
        label="User name"
        value={username}
        onChange={setUsername}
        help="Use a local account with the read-only role."
      />
      <Field
        id="unifi-password"
        label="Password"
        type="password"
        value={password}
        onChange={setPassword}
        help={
          integration.secretSavedAt !== null
            ? `Saved ${shortDate(integration.secretSavedAt)}. Leave blank to keep it.`
            : "Stored on this machine and never shown again."
        }
      />
      <Field id="unifi-site" label="Site" value={site} onChange={setSite} />
      <div className="field">
        <label className="toggle">
          <input type="checkbox" checked={verify} onChange={(event) => setVerify(event.target.checked)} />
          Verify the controller’s certificate
        </label>
        <span className="small muted">
          Turn off only for a controller on this same machine, whose own certificate is self-signed.
        </span>
      </div>
    </IntegrationCard>
  );
}

function PiholeIntegration({ integration, onSaved, part }: CardProps<PiholeConfig> & { part: ReactNode }) {
  const c = integration.config;
  const [url, setUrl] = useState(c?.url ?? "");
  const [password, setPassword] = useState("");
  const [verify, setVerify] = useState(c?.verify_tls ?? true);

  return (
    <IntegrationCard
      id="pihole"
      title="Pi-hole"
      part={part}
      about="Adds a Pi-hole page with the last 24 hours of lookups, read from Pi-hole 6 once a minute. Nothing on Pi-hole is changed."
      integration={integration}
      onSaved={(all) => {
        setPassword("");
        onSaved(all);
      }}
      body={() => ({
        config: { url: url.trim(), verify_tls: verify },
        ...(password ? { password } : {}),
      })}
    >
      <Field id="pihole-url" label="Pi-hole address" value={url} onChange={setUrl} placeholder="http://192.168.1.2" />
      <Field
        id="pihole-password"
        label="App password"
        type="password"
        value={password}
        onChange={setPassword}
        help={
          integration.secretSavedAt !== null
            ? `Saved ${shortDate(integration.secretSavedAt)}. Leave blank to keep it.`
            : "Make one in Pi-hole under Settings > Web interface / API. Stored on this machine and never shown again."
        }
      />
      <div className="field">
        <label className="toggle">
          <input type="checkbox" checked={verify} onChange={(event) => setVerify(event.target.checked)} />
          Verify Pi-hole’s certificate
        </label>
        <span className="small muted">Applies to an https address only.</span>
      </div>
    </IntegrationCard>
  );
}

function InfluxIntegration({ integration, onSaved }: CardProps<InfluxConfig>) {
  const c = integration.config;
  const [url, setUrl] = useState(c?.url ?? "");
  const [org, setOrg] = useState(c?.org ?? "");
  const [bucket, setBucket] = useState(c?.bucket ?? "");
  const [host, setHost] = useState(c?.host ?? "");
  const [iface, setIface] = useState(c?.interface ?? "eth0");
  const [minutes, setMinutes] = useState(String(c?.alert_minutes ?? 5));
  const [token, setToken] = useState("");
  const [verify, setVerify] = useState(c?.verify_tls ?? true);

  return (
    <IntegrationCard
      id="influxdb"
      title="Device Health"
      nested
      about="Adds a Device Health page to the Pi-hole page, with the machine’s CPU, memory, disk and network, read from InfluxDB 2 where Telegraf sends them. Alerts you when the readings stop. Nothing in InfluxDB is changed."
      integration={integration}
      onSaved={(all) => {
        setToken("");
        onSaved(all);
      }}
      body={() => ({
        config: {
          url: url.trim(),
          org: org.trim(),
          bucket: bucket.trim(),
          host: host.trim(),
          interface: iface.trim(),
          alert_minutes: /^\d+$/.test(minutes.trim()) ? Number(minutes) : minutes,
          verify_tls: verify,
        },
        ...(token ? { password: token } : {}),
      })}
    >
      <Field id="influx-url" label="InfluxDB address" value={url} onChange={setUrl} placeholder="http://192.168.1.2:8086" />
      <Field id="influx-org" label="Organization" value={org} onChange={setOrg} />
      <Field id="influx-bucket" label="Bucket" value={bucket} onChange={setBucket} />
      <Field
        id="influx-token"
        label="API token"
        type="password"
        value={token}
        onChange={setToken}
        help={
          integration.secretSavedAt !== null
            ? `Saved ${shortDate(integration.secretSavedAt)}. Leave blank to keep it.`
            : "A token that can only read the bucket is enough. Stored on this machine and never shown again."
        }
      />
      <Field
        id="influx-host"
        label="Machine name"
        value={host}
        onChange={setHost}
        help="The host name Telegraf puts on its readings."
      />
      <Field id="influx-interface" label="Network interface" value={iface} onChange={setIface} />
      <Field
        id="influx-minutes"
        label="Alert after"
        type="number"
        value={minutes}
        onChange={setMinutes}
        help="Minutes without a reading, 2 to 60."
      />
      <div className="field">
        <label className="toggle">
          <input type="checkbox" checked={verify} onChange={(event) => setVerify(event.target.checked)} />
          Verify InfluxDB’s certificate
        </label>
        <span className="small muted">Applies to an https address only.</span>
      </div>
    </IntegrationCard>
  );
}

/** A whole number as a number, and anything else as typed, for the API to refuse. */
const whole = (value: string) => (/^\d+$/.test(value.trim()) ? Number(value) : value);

function WanIntegration({ integration, onSaved, part }: CardProps<WanConfig> & { part: ReactNode }) {
  const c = integration.config;
  const [router, setRouter] = useState(c?.router ?? "");
  const [targets, setTargets] = useState((c?.targets ?? ["1.1.1.1", "8.8.8.8"]).join(", "));
  const [latency, setLatency] = useState(String(c?.latency_ms ?? 100));
  const [loss, setLoss] = useState(String(c?.loss_percent ?? 5));
  const [minutes, setMinutes] = useState(String(c?.poor_minutes ?? 5));
  const [hours, setHours] = useState(c ? String(c.speed_hours ?? "") : "6");

  return (
    <IntegrationCard
      id="wan"
      title="WAN"
      part={part}
      about="Adds a WAN module, chosen at the top of the page, that watches your internet connection: whether it works, its latency, lost pings and speed. Alerts you when the internet or the router stops answering, or the connection is poor."
      integration={integration}
      onSaved={onSaved}
      body={() => ({
        config: {
          router: router.trim() || null,
          targets: targets.split(/[\s,]+/).filter(Boolean),
          latency_ms: whole(latency),
          loss_percent: whole(loss),
          poor_minutes: whole(minutes),
          speed_hours: hours.trim() ? whole(hours) : null,
        },
      })}
    >
      <Field
        id="wan-router"
        label="Router"
        value={router}
        onChange={setRouter}
        placeholder="192.168.1.1"
        help="Its IP address. Leave it blank to use the one Outpost finds."
      />
      <Field
        id="wan-targets"
        label="Internet addresses to ping"
        value={targets}
        onChange={setTargets}
        help="One to three IP addresses outside your home, with commas between them."
      />
      <Field
        id="wan-latency"
        label="Poor above (ms)"
        type="number"
        value={latency}
        onChange={setLatency}
        help="How long an answer may take."
      />
      <Field id="wan-loss" label="Poor above (% lost)" type="number" value={loss} onChange={setLoss} />
      <Field
        id="wan-minutes"
        label="Alert when poor for"
        type="number"
        value={minutes}
        onChange={setMinutes}
        help="Minutes, 2 to 60."
      />
      <Field
        id="wan-hours"
        label="Speed test every"
        type="number"
        value={hours}
        onChange={setHours}
        help="Hours. Leave it blank to test only when you ask. Each test fills the line for about 15 seconds, using Cloudflare’s speed test service."
      />
    </IntegrationCard>
  );
}

function RouterIntegration({ integration, onSaved }: CardProps<RouterConfig>) {
  const c = integration.config;
  const [url, setUrl] = useState(c?.url ?? "");
  const [port, setPort] = useState(c?.port ?? "eth0");
  const [community, setCommunity] = useState("");

  return (
    <IntegrationCard
      id="router"
      title="Router"
      nested
      about="Adds the router’s uptime, traffic and port errors to the WAN module, read over SNMP. Nothing on the router is changed. Needs WAN to be on."
      integration={integration}
      onSaved={(all) => {
        setCommunity("");
        onSaved(all);
      }}
      body={() => ({
        config: { url: url.trim(), port: port.trim() },
        ...(community ? { password: community } : {}),
      })}
    >
      <Field id="router-url" label="Router address" value={url} onChange={setUrl} placeholder="192.168.1.1" />
      <Field
        id="router-community"
        label="SNMP community"
        type="password"
        value={community}
        onChange={setCommunity}
        help={
          integration.secretSavedAt !== null
            ? `Saved ${shortDate(integration.secretSavedAt)}. Leave blank to keep it.`
            : "A read-only one is enough. Stored on this machine and never shown again."
        }
      />
      <Field
        id="router-port"
        label="Internet port"
        value={port}
        onChange={setPort}
        help="The port the internet comes in on. Test lists the router’s ports if this one is wrong."
      />
    </IntegrationCard>
  );
}

/** Optional outside sources (PRD-0003 R1). Discord has its own card. */
export function IntegrationsSection() {
  const [all, setAll] = useState<Integrations | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getIntegrations()
      .then((read) => live && setAll(read))
      .catch((cause: unknown) => live && setError(messageOf(cause)));
    return () => {
      live = false;
    };
  }, []);


  // The cards keep what is being typed; only their status follows what is read here.
  const saves = useRef(0);
  usePoll(() => {
    const before = saves.current;
    getIntegrations()
      .then((read) => {
        // A save meanwhile is newer than this read.
        if (saves.current !== before) return;
        setAll(read);
        setError(null);
      })
      // The next one may work, and what is shown says when it was last read.
      .catch(() => {});
  });

  const saved = (next: Integrations) => {
    saves.current += 1;
    setAll(next);
    window.dispatchEvent(new Event(INTEGRATIONS_CHANGED));
  };

  return (
    <section aria-labelledby="s-integrations" className="integrations">
      <h2 id="s-integrations">Integrations</h2>
      <p className="muted small">
        Optional. Each one is off until you turn it on, and Outpost contacts nothing for one that is off.
      </p>
      {error !== null ? (
        <p role="alert">Integrations could not be loaded: {error}</p>
      ) : all === null ? (
        <p className="muted" role="status">
          Loading integrations…
        </p>
      ) : (
        <>
          <DnsIntegration integration={all.dns} onSaved={saved} />
          <UnifiIntegration integration={all.unifi} onSaved={saved} />
          <PiholeIntegration
            integration={all.pihole}
            onSaved={saved}
            part={<InfluxIntegration integration={all.influxdb} onSaved={saved} />}
          />
          <WanIntegration
            integration={all.wan}
            onSaved={saved}
            part={<RouterIntegration integration={all.router} onSaved={saved} />}
          />
        </>
      )}
    </section>
  );
}
