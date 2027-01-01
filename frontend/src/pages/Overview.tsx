import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { type Overview as OverviewData, getOverview, messageOf } from "../api";
import { DeviceTable } from "../components/DeviceTable";
import { DnsCard } from "../components/DnsCard";
import { DownNowItem } from "../components/DownNowItem";
import { OverviewTiles } from "../components/OverviewTiles";
import { plural } from "../format";
import { usePoll } from "../usePoll";

/** The overview: the four counts (R15), Down now (R14), what needs review, and the device list. */
export function Overview() {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);

  const load = useCallback(() => {
    getOverview()
      .then((next) => {
        setData(next);
        setError(null);
      })
      .catch((cause: unknown) => setError(messageOf(cause)));
  }, []);

  useEffect(load, [load]);
  usePoll(load);

  function reloadAll() {
    load();
    setRefresh((n) => n + 1);
  }

  const toReview = data ? data.new + data.notRecognized : 0;

  return (
    <main className="narrow">
      <h1>Network</h1>
      {error ? (
        <p role="alert">The overview could not be loaded: {error}</p>
      ) : !data ? (
        <p className="muted" role="status">
          Loading…
        </p>
      ) : (
        <>
          <OverviewTiles data={data} />
          {data.dns !== null && <DnsCard dns={data.dns} onChanged={load} />}
          <div className="row">
            <section className={`card${data.downNow.length > 0 ? " alarm" : ""}`} aria-label="Down now">
              <h2>Down now</h2>
              {data.downNow.length === 0 ? (
                <p className="muted">No watched device is down.</p>
              ) : (
                <ul className="plain">
                  {data.downNow.map((device) => (
                    <DownNowItem key={device.id} device={device} onMuted={reloadAll} />
                  ))}
                </ul>
              )}
            </section>
            <section className={`card${toReview > 0 ? " flag" : ""}`} aria-label="Needs your review">
              <h2>Needs your review</h2>
              {toReview === 0 ? (
                <p className="muted">Nothing waits for review.</p>
              ) : (
                <>
                  <p>
                    <b>{plural(data.new, "new device")}</b> to name, and <b>{data.notRecognized}</b> you marked Not
                    recognized.
                  </p>
                  <p className="muted small">New devices are not watched until you name them.</p>
                  <Link to="/review" className="button primary">
                    Review {plural(toReview, "device")}
                  </Link>
                </>
              )}
            </section>
          </div>
        </>
      )}
      <DeviceTable refresh={refresh} />
    </main>
  );
}
