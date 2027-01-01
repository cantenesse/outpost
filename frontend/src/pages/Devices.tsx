import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getMonitorStatus } from "../api";
import { DeviceTable } from "../components/DeviceTable";

/** Every device, filtered and searched (R34, R35). */
export function Devices() {
  const [waiting, setWaiting] = useState(0);

  useEffect(() => {
    let live = true;
    getMonitorStatus()
      .then((status) => live && setWaiting(status.newDevices))
      // The button works without the count, and the header says when the monitor cannot be read.
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  return (
    <main className="narrow">
      <div className="title-row">
        <h1>Devices</h1>
        <Link className={`button push${waiting > 0 ? " primary" : ""}`} to="/review">
          Review{waiting > 0 && ` ${waiting} new`}
        </Link>
      </div>
      <DeviceTable />
    </main>
  );
}
