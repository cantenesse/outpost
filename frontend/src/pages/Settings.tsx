import { type FormEvent, useEffect, useState } from "react";
import {
  ApiError,
  getDiscord,
  getSettings,
  messageOf,
  type NetworkSettings,
  saveSettings,
  type SettingsUpdate,
} from "../api";
import { Appearance } from "../components/Appearance";
import { ChangePassword } from "../components/ChangePassword";
import { DeviceTypesSection } from "../components/DeviceTypesSection";
import { DiscordCard } from "../components/DiscordCard";
import { IntegrationsSection } from "../components/IntegrationsSection";
import { SendTest } from "../components/SendTest";

/** Every value as the form holds it: numbers and times as typed, so a bad entry reaches the API's 422. */
type Form = {
  networkRange: string;
  checkInterval: string;
  downAfter: string;
  repeatedOutageLimit: string;
  watchNewDevices: boolean;
  alertOnRejoin: boolean;
  phoneNotifications: boolean;
  ntfyTopicUrl: string;
  quietHoursOn: boolean;
  quietStart: string;
  quietEnd: string;
  chatEnabled: boolean;
  retentionMonths: string;
  discordAlerts: boolean;
  mentionDown: boolean;
  mentionNewDevices: boolean;
  mentionUp: boolean;
  mentionDailySummary: boolean;
  discordShowAddresses: boolean;
  dailySummaryEnabled: boolean;
  dailySummaryTime: string;
};

/** The Discord channel's name once Discord is connected; null while it is not. */
type DiscordChannel = { kind: "loading" } | { kind: "known"; channel: string | null };

function toForm(values: NetworkSettings): Form {
  return {
    networkRange: values.network_range ?? "",
    checkInterval: String(values.check_interval_seconds),
    downAfter: String(values.down_after_minutes),
    repeatedOutageLimit: String(values.repeated_outage_limit),
    watchNewDevices: values.watch_new_devices,
    alertOnRejoin: values.alert_on_not_recognized_rejoin,
    phoneNotifications: values.phone_notifications,
    ntfyTopicUrl: values.ntfy_topic_url ?? "",
    quietHoursOn: values.quiet_hours !== null,
    quietStart: values.quiet_hours?.start.slice(0, 5) ?? "23:00",
    quietEnd: values.quiet_hours?.end.slice(0, 5) ?? "07:00",
    chatEnabled: values.chat_enabled,
    retentionMonths: String(values.retention_months),
    discordAlerts: values.discord_alerts,
    mentionDown: values.discord_mentions.down,
    mentionNewDevices: values.discord_mentions.new_devices,
    mentionUp: values.discord_mentions.up,
    mentionDailySummary: values.discord_mentions.daily_summary,
    discordShowAddresses: values.discord_show_addresses,
    dailySummaryEnabled: values.daily_summary_enabled,
    dailySummaryTime: values.daily_summary_time.slice(0, 5),
  };
}

/** A blank or non-numeric entry is sent as typed so the API names the field in its 422. */
function number(text: string): number | string {
  const value = Number(text);
  return text.trim() !== "" && Number.isInteger(value) ? value : text;
}

function toUpdate(form: Form): SettingsUpdate {
  return {
    network_range: form.networkRange.trim() === "" ? null : form.networkRange.trim(),
    check_interval_seconds: number(form.checkInterval),
    down_after_minutes: number(form.downAfter),
    repeated_outage_limit: number(form.repeatedOutageLimit),
    watch_new_devices: form.watchNewDevices,
    alert_on_not_recognized_rejoin: form.alertOnRejoin,
    phone_notifications: form.phoneNotifications,
    ntfy_topic_url: form.ntfyTopicUrl.trim() === "" ? null : form.ntfyTopicUrl.trim(),
    quiet_hours: form.quietHoursOn ? { start: form.quietStart, end: form.quietEnd } : null,
    chat_enabled: form.chatEnabled,
    retention_months: number(form.retentionMonths),
    discord_alerts: form.discordAlerts,
    discord_mentions: {
      down: form.mentionDown,
      new_devices: form.mentionNewDevices,
      up: form.mentionUp,
      daily_summary: form.mentionDailySummary,
    },
    discord_show_addresses: form.discordShowAddresses,
    daily_summary_enabled: form.dailySummaryEnabled,
    // The time input gives 08:00; the API reads and writes 08:00:00.
    daily_summary_time: /^\d{2}:\d{2}$/.test(form.dailySummaryTime) ? `${form.dailySummaryTime}:00` : form.dailySummaryTime,
  };
}

type Save = { kind: "idle" } | { kind: "saving" } | { kind: "saved" } | { kind: "failed"; messages: string[] };

export function Settings() {
  const [form, setForm] = useState<Form | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [save, setSave] = useState<Save>({ kind: "idle" });
  const [discord, setDiscord] = useState<DiscordChannel>({ kind: "loading" });

  useEffect(() => {
    let live = true;
    getSettings()
      .then((read) => live && setForm(toForm(read.values)))
      .catch((cause: unknown) => live && setLoadError(messageOf(cause)));
    // Only for the Discord switch's label; the Discord card shows its own errors.
    getDiscord()
      .then(
        (state) =>
          live &&
          setDiscord({
            kind: "known",
            channel: state.status === "connected" && state.channel ? state.channel.name : null,
          }),
      )
      .catch(() => live && setDiscord({ kind: "known", channel: null }));
    return () => {
      live = false;
    };
  }, []);

  if (loadError) {
    return (
      <main className="narrow">
        <h1>Settings</h1>
        <p role="alert">Settings could not be loaded: {loadError}</p>
      </main>
    );
  }
  if (!form) {
    return (
      <main className="narrow">
        <h1>Settings</h1>
        <p className="muted" role="status" aria-live="polite">
          Loading settings…
        </p>
      </main>
    );
  }

  const discordChannel = discord.kind === "known" ? discord.channel : null;

  function set<K extends keyof Form>(key: K, value: Form[K]) {
    setForm((current) => (current ? { ...current, [key]: value } : current));
    setSave({ kind: "idle" });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!form) return;
    setSave({ kind: "saving" });
    try {
      const read = await saveSettings(toUpdate(form));
      setForm(toForm(read.values));
      setSave({ kind: "saved" });
    } catch (cause: unknown) {
      const messages = cause instanceof ApiError && cause.messages.length > 0 ? cause.messages : [messageOf(cause)];
      setSave({ kind: "failed", messages });
    }
  }

  return (
    <main className="narrow">
      <div className="actions">
        <h1>Settings</h1>
        <span className="muted">Network module</span>
      </div>
      <form onSubmit={submit} aria-label="Settings" style={{ display: "contents" }}>
        <div className="row">
          <section className="card" aria-labelledby="s-network">
            <h2 id="s-network">Network</h2>
            <div className="field">
              <label htmlFor="network-range">Network range</label>
              <input
                id="network-range"
                type="text"
                className="mono"
                placeholder="Not confirmed yet"
                value={form.networkRange}
                onChange={(e) => set("networkRange", e.target.value)}
              />
              <span className="small muted">Nothing is scanned until the range is confirmed.</span>
            </div>
            <div className="field">
              <label htmlFor="check-interval">Check every</label>
              <span className="unit">
                <input
                  id="check-interval"
                  type="number"
                  value={form.checkInterval}
                  onChange={(e) => set("checkInterval", e.target.value)}
                />
                seconds
              </span>
              <span className="small muted">Each check looks at every known device and looks for new ones.</span>
            </div>
          </section>
          <section className="card" aria-labelledby="s-updown">
            <h2 id="s-updown">Up and down</h2>
            <div className="field">
              <label htmlFor="down-after">Down after</label>
              <span className="unit">
                <input
                  id="down-after"
                  type="number"
                  value={form.downAfter}
                  onChange={(e) => set("downAfter", e.target.value)}
                />
                minutes
              </span>
              <span className="small muted">The default. A device can have its own value.</span>
            </div>
            <div className="field">
              <label htmlFor="repeated-outages">Repeated outages</label>
              <span className="unit">
                After
                <input
                  id="repeated-outages"
                  type="number"
                  value={form.repeatedOutageLimit}
                  onChange={(e) => set("repeatedOutageLimit", e.target.value)}
                />
                in an hour, send one combined alert
              </span>
              <span className="small muted">Stops a device that keeps dropping from filling your phone.</span>
            </div>
          </section>
        </div>
        <div className="row">
          <section className="card" aria-labelledby="s-new">
            <h2 id="s-new">New devices</h2>
            <div className="field">
              <span className="label">Watching</span>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.watchNewDevices}
                  onChange={(e) => set("watchNewDevices", e.target.checked)}
                />
                Watch new devices before I name them
              </label>
              <span className="small muted">Off: a new device is only watched after you keep it.</span>
            </div>
            <div className="field">
              <span className="label">Not recognized</span>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.alertOnRejoin}
                  onChange={(e) => set("alertOnRejoin", e.target.checked)}
                />
                Alert me each time a device I did not recognize rejoins
              </label>
            </div>
          </section>
          <section className="card" aria-labelledby="s-alerts">
            <h2 id="s-alerts">Alerts</h2>
            <div className="field">
              <span className="label">Send alerts to</span>
              <label className="toggle">
                <input type="checkbox" checked disabled />
                Chat (always on)
              </label>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.phoneNotifications}
                  onChange={(e) => set("phoneNotifications", e.target.checked)}
                />
                A notification on my phone, through ntfy
              </label>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={discordChannel !== null && form.discordAlerts}
                  disabled={discordChannel === null}
                  onChange={(e) => set("discordAlerts", e.target.checked)}
                />
                {discordChannel !== null ? `Discord, # ${discordChannel}` : "Discord, once it is connected below"}
              </label>
              {discordChannel !== null && form.discordAlerts && form.phoneNotifications && (
                <span className="small muted">With ntfy and Discord both on, your phone gets each alert twice.</span>
              )}
            </div>
            <div className="field">
              <label htmlFor="ntfy-url">ntfy topic URL</label>
              <input
                id="ntfy-url"
                type="url"
                placeholder="https://ntfy.sh/your-topic"
                value={form.ntfyTopicUrl}
                onChange={(e) => set("ntfyTopicUrl", e.target.value)}
              />
              <span className="small muted">Subscribe to this topic in the ntfy app on your phone.</span>
            </div>
            <div className="field">
              <span className="label">Quiet hours</span>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.quietHoursOn}
                  onChange={(e) => set("quietHoursOn", e.target.checked)}
                />
                Quiet hours
              </label>
              {form.quietHoursOn && (
                <span className="unit">
                  <label htmlFor="quiet-start" className="small">
                    From
                  </label>
                  <input
                    id="quiet-start"
                    type="time"
                    value={form.quietStart}
                    onChange={(e) => set("quietStart", e.target.value)}
                  />
                  <label htmlFor="quiet-end" className="small">
                    to
                  </label>
                  <input
                    id="quiet-end"
                    type="time"
                    value={form.quietEnd}
                    onChange={(e) => set("quietEnd", e.target.value)}
                  />
                </span>
              )}
              <span className="small muted">
                Alerts still land in chat. In Discord they are posted without a notification, and one summary that
                mentions you is posted when quiet hours end. ntfy gets one summary.
              </span>
            </div>
            <SendTest />
          </section>
        </div>
        <div className="row">
          <section className="card" aria-labelledby="s-in-discord">
            <h2 id="s-in-discord">In Discord</h2>
            <div className="field">
              <span className="label">Mention me for</span>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.mentionDown}
                  onChange={(e) => set("mentionDown", e.target.checked)}
                />
                Down alerts
              </label>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.mentionNewDevices}
                  onChange={(e) => set("mentionNewDevices", e.target.checked)}
                />
                New and Not recognized devices
              </label>
              <label className="toggle">
                <input type="checkbox" checked={form.mentionUp} onChange={(e) => set("mentionUp", e.target.checked)} />
                Up alerts
              </label>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.mentionDailySummary}
                  onChange={(e) => set("mentionDailySummary", e.target.checked)}
                />
                The daily summary
              </label>
              <span className="small muted">A mention notifies your phone even if you set the channel to mentions only.</span>
            </div>
            <div className="field">
              <span className="label">Daily summary</span>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.dailySummaryEnabled}
                  onChange={(e) => set("dailySummaryEnabled", e.target.checked)}
                />
                Post a summary of the day before
              </label>
              <input
                type="time"
                aria-label="Summary time"
                value={form.dailySummaryTime}
                disabled={!form.dailySummaryEnabled}
                onChange={(e) => set("dailySummaryTime", e.target.value)}
              />
              <span className="small muted">Posted on quiet days too. It also appears in chat here.</span>
            </div>
            <div className="field">
              <span className="label">Addresses</span>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.discordShowAddresses}
                  onChange={(e) => set("discordShowAddresses", e.target.checked)}
                />
                Show IP and hardware addresses in Discord messages
              </label>
              <span className="small muted">Off: Discord messages name the device and maker only.</span>
            </div>
          </section>
          <section className="card" aria-labelledby="s-chat">
            <h2 id="s-chat">Chat</h2>
            <div className="field">
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={form.chatEnabled}
                  onChange={(e) => set("chatEnabled", e.target.checked)}
                />
                Chat is on
              </label>
            </div>
            <p className="small muted">
              Chat answers here and in the Discord channel, with the language model that runs on this machine.
              Questions and answers in Discord pass through Discord. With chat off, alerts, buttons and the daily
              summary still work.
            </p>
          </section>
        </div>
        <div className="row">
          <section className="card" aria-labelledby="s-records">
            <h2 id="s-records">Records</h2>
            <div className="field">
              <label htmlFor="retention">Keep history for</label>
              <span className="unit">
                <input
                  id="retention"
                  type="number"
                  value={form.retentionMonths}
                  onChange={(e) => set("retentionMonths", e.target.value)}
                />
                months
              </span>
              <span className="small muted">Older checks and activity are deleted.</span>
            </div>
          </section>
        </div>
        {save.kind === "failed" && (
          <div role="alert">
            Settings were not saved:
            <ul>
              {save.messages.map((message) => (
                <li key={message}>{message}</li>
              ))}
            </ul>
          </div>
        )}
        {save.kind === "saved" && <p role="status">Settings saved.</p>}
        <button type="submit" className="primary" disabled={save.kind === "saving"}>
          {save.kind === "saving" ? "Saving…" : "Save settings"}
        </button>
      </form>
      <DeviceTypesSection />
      <IntegrationsSection />
      <DiscordCard />
      <Appearance />
      <section className="card" aria-labelledby="s-sign-in">
        <h2 id="s-sign-in">Sign-in</h2>
        <p className="small" style={{ marginBottom: 12 }}>
          Signed in. This site answers only on the home network.
        </p>
        <ChangePassword />
      </section>
    </main>
  );
}
