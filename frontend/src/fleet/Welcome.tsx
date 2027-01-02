import { useState } from "react";
import { Badge } from "./Badge";
import { Fleet } from "./Fleet";
import type { Desk } from "./transport";

type Launch = { mode: "demo" } | { mode: "usb"; model: string | null }
  | { mode: "venue"; event: string; token: string; port: number };
type Props = { desk: Desk; open: (launch: Launch) => Promise<void>; close: () => Promise<boolean> };

export function Welcome({ desk, open, close }: Props) {
  const [mode, setMode] = useState<Launch["mode"]>("demo");
  const [active, setActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function select(next: Launch["mode"]) {
    setMode(next);
    setError("");
  }
  async function start(form: FormData) {
    if (busy) return;
    setBusy(true);
    setError("");
    const value = (key: string) => String(form.get(key) ?? "").trim();
    try {
      if (mode === "venue") await open({ mode, event: value("event"), token: value("token"), port: Number(value("port")) });
      else if (mode === "usb") await open({ mode, model: value("model") || null });
      else await open({ mode });
      setActive(true);
    } catch (e) {
      setError(typeof e === "string" ? e : "Could not open the dashboard. Please try again.");
    } finally {
      setBusy(false);
    }
  }
  async function exit() {
    if (busy) return;
    setBusy(true);
    try {
      if (await close()) {
        setActive(false);
        select("demo");
      }
    } catch {
      setActive(false);
      setError("Could not disconnect. Close and reopen EDITH.");
    } finally {
      setBusy(false);
    }
  }
  if (active) return <Fleet desk={desk} initial={{event: "desktop", token: ""}} demo={mode === "demo"} onExit={exit} />;
  return <>
    <header><b className="brand"><i aria-hidden="true" />EDITH</b><span className="product">Desktop</span></header>
    <main>
      <section id="entry">
        <form id="login" key={mode} autoComplete="off" aria-busy={busy}
          onSubmit={e => {e.preventDefault(); void start(new FormData(e.currentTarget));}}>
          {mode === "demo" ? <>
            <p className="eyebrow">Audience Q&amp;A</p>
            <h1>Event dashboard</h1>
            <p>Try a sample event with six virtual badges. Start Q&amp;A to see questions land on the board.</p>
          </> : <>
            <button type="button" className="back" disabled={busy} onClick={() => select("demo")}>← Back</button>
            {mode === "venue" ? <>
              <h1>Connect to venue</h1>
              <p>Use an event already running on this PC.</p>
              <label>Event ID<input name="event" required maxLength={90} spellCheck={false} /></label>
              <label>Operator token<input name="token" type="password" required maxLength={512} autoComplete="off" /></label>
              <label>Local port<input name="port" type="number" min={1} max={65535} required defaultValue={8781} /></label>
            </> : <>
              <h1>USB badge</h1>
              <p>Connect a badge and enter a local Faster-Whisper model folder for CPU transcription. Leave it blank to use saved settings. Models are not included.</p>
              <label>Model folder<input name="model" placeholder="D:\Models\faster-whisper" spellCheck={false} /></label>
            </>}
          </>}
          <button id="enter" type="submit" disabled={busy}>
            {busy ? "Opening…" : mode === "demo" ? "Try sample event" : mode === "venue" ? "Connect" : "Open USB dashboard"}
            <span aria-hidden="true">→</span>
          </button>
          {error && <p id="error" role="alert">{error}</p>}
          {mode === "demo" && <div className="other-modes">
            <button type="button" disabled={busy} onClick={() => select("venue")}>Connect to venue</button>
            <button type="button" disabled={busy} onClick={() => select("usb")}>USB badge</button>
          </div>}
        </form>
        <Badge />
      </section>
    </main>
  </>;
}
