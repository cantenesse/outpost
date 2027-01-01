import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { type AuthState, getAuthState, messageOf, signOut } from "./api";
import { ChatPage } from "./chat/ChatPage";
import { WithChat } from "./chat/WithChat";
import { Header } from "./components/Header";
import { Activity } from "./pages/Activity";
import { ConfirmRange } from "./pages/ConfirmRange";
import { Device } from "./pages/Device";
import { Devices } from "./pages/Devices";
import { Overview } from "./pages/Overview";
import { DeviceHealth } from "./pages/DeviceHealth";
import { Pihole } from "./pages/Pihole";
import { Review } from "./pages/Review";
import { SetPassword } from "./pages/SetPassword";
import { Settings } from "./pages/Settings";
import { SignIn } from "./pages/SignIn";
import { Wan } from "./pages/Wan";

export function App() {
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [monitorRefresh, setMonitorRefresh] = useState(0);

  const load = useCallback(() => {
    setError(null);
    getAuthState()
      .then(setAuth)
      .catch((cause: unknown) => setError(messageOf(cause)));
  }, []);

  useEffect(load, [load]);

  async function handleSignOut() {
    try {
      await signOut();
    } finally {
      load();
    }
  }

  if (error) {
    return (
      <main className="gate">
        <p role="alert">Outpost is not reachable: {error}</p>
        <button type="button" onClick={load}>
          Try again
        </button>
      </main>
    );
  }
  if (!auth) {
    return (
      <main className="gate">
        <p className="muted" role="status">
          Loading…
        </p>
      </main>
    );
  }
  if (!auth.passwordSet) return <SetPassword onDone={load} />;
  if (!auth.signedIn) return <SignIn onSignedIn={load} />;

  return (
    <BrowserRouter>
      <Header onSignOut={handleSignOut} monitorRefresh={monitorRefresh} />
      <Routes>
        <Route path="/devices" element={<Devices />} />
        <Route
          path="/devices/:id"
          element={
            <WithChat>
              <Device />
            </WithChat>
          }
        />
        <Route
          path="/review"
          element={
            <WithChat>
              <Review />
            </WithChat>
          }
        />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/activity" element={<Activity />} />
        <Route path="/pihole" element={<Pihole />} />
        <Route path="/pihole/health" element={<DeviceHealth />} />
        <Route path="/wan" element={<Wan />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/range" element={<ConfirmRange onConfirmed={() => setMonitorRefresh((n) => n + 1)} />} />
        <Route
          path="*"
          element={
            <WithChat>
              <Overview />
            </WithChat>
          }
        />
      </Routes>
    </BrowserRouter>
  );
}
