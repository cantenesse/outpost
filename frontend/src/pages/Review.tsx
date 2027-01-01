import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { type ReviewList, getReview, messageOf } from "../api";
import { FirstScanTable } from "../components/FirstScanTable";
import { ReviewCard } from "../components/ReviewCard";

/** New and Not recognized devices, and what Chris decides about each (mock 03). */
export function Review() {
  const [review, setReview] = useState<ReviewList | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getReview()
      .then(setReview)
      .catch((cause: unknown) => setError(messageOf(cause)));
  }, []);

  return (
    <main className="narrow">
      <div className="title-row">
        <h1>Review devices</h1>
        {review && (
          <span className="muted">
            {review.new} new, {review.notRecognized} not recognized
          </span>
        )}
        <Link className="button push" to="/devices">
          Back to Devices
        </Link>
      </div>
      <p className="muted">
        A device is new when its hardware address has not been on this network before. Nothing here is blocked or
        changed on the device. You decide what each one is.
      </p>
      {error ? (
        <p role="alert">Review could not be loaded: {error}</p>
      ) : !review ? (
        <p className="muted" role="status">
          Loading…
        </p>
      ) : review.devices.length === 0 ? (
        <div className="card">
          <p>Nothing to review. Each new device appears here when the monitor first sees it.</p>
        </div>
      ) : review.firstScan ? (
        <FirstScanTable devices={review.devices} types={review.types} onDone={setReview} />
      ) : (
        review.devices.map((device) => (
          <ReviewCard key={device.id} device={device} keptDevices={review.keptDevices} types={review.types} onDone={setReview} />
        ))
      )}
    </main>
  );
}
