import { useState } from "react";
import { Badge } from "./Badge";
import { Fleet } from "./Fleet";
import type { Desk } from "./transport";

type Launch = { mode: "demo" } | { mode: "usb"; model: string | null }
  | { mode: "venue"; event: string; token: string; port: number };
type Props = { desk: Desk; open: (launch: Launch) => Promise<void>; close: () => Promise<boolean> };

export function Welcome({ desk, open, close }: Props) {
  const [mode, setMode] = useState<Launch["mode"]>("venue");
  const [active, setActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function select(next: Launch["mode"]) {
    setMode(next);
    setError("");
  }
  async function start(form: FormData, choice = mode) {
    if (busy) return;
    setBusy(true);
    setError("");
    const value = (key: string) => String(form.get(key) ?? "").trim();
    try {
      if (choice === "venue") await open({ mode: choice, event: value("event"), token: value("token"), port: Number(value("port")) });
      else if (choice === "usb") await open({ mode: choice, model: value("model") || null });
      else await open({ mode: choice });
      setMode(choice);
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
        select("venue");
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
          {mode === "venue" ? <>
            <p className="eyebrow">Audience Q&amp;A</p>
            <h1>Event dashboard</h1>
            <p>Paste your operator token to open the event running on this PC.</p>
            <label>Operator token<input name="token" type="password" required maxLength={512} autoComplete="off" /></label>
            <details>
              <summary>Advanced</summary>
              <label>Event ID<input name="event" placeholder="Detect automatically" maxLength={90} spellCheck={false} /></label>
              <label>Local port<input name="port" type="number" min={1} max={65535} required defaultValue={8781} /></label>
            </details>
          </> : <>
            <button type="button" className="back" disabled={busy} onClick={() => select("venue")}>← Back</button>
            <h1>USB badge</h1>
            <p>Enter a local Faster-Whisper model folder for CPU transcription. Leave it blank to use saved settings. Models are separate.</p>
            <label>Model folder<input name="model" placeholder="D:\Models\faster-whisper" spellCheck={false} /></label>
          </>}
          <button id="enter" type="submit" disabled={busy}>
            {busy ? "Opening…" : mode === "venue" ? "Connect to venue" : "Open USB dashboard"}
            <span aria-hidden="true">→</span>
          </button>
          {error && <p id="error" role="alert">{error}</p>}
          {mode === "venue" && <div className="other-modes">
            <button type="button" disabled={busy} onClick={() => start(new FormData(), "demo")}>Try sample event</button>
            <button type="button" disabled={busy} onClick={() => select("usb")}>USB badge</button>
          </div>}
        </form>
        <Badge />
      </section>
    </main>
  </>;
}
