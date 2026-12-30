import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Board } from "./Board";
import { Dashboard, Header } from "./Dashboard";
import { request, type Connection, type Role } from "./session";

const identifier = "[a-zA-Z0-9_\\-]{1,90}";
const initialId = /^#[a-zA-Z0-9_-]{1,90}$/.test(location.hash) ? location.hash.slice(1) : "";

// Private workflows are isolated from the live board and the rehearsal.
const review = new URLSearchParams(location.search).has("review");

function Venue() {
  const [view, setView] = useState<Role | "open">(review || initialId ? "stage" : "open");
  const [session, setSession] = useState<Connection>();
  const [sid, setSid] = useState(initialId);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const opening = useRef<{ params: string; operation: string } | null>(null);
  const pending = useRef<AbortController | null>(null);
  const open = view === "open";
  const leave = useCallback((reason: string) => {
    pending.current?.abort();
    pending.current = null;
    setBusy(false);
    setSession(undefined);
    setMessage(reason);
  }, []);

  async function enter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const token = String(form.get("key")).trim();
    event.currentTarget.querySelector<HTMLInputElement>("#key")!.value = "";
    setMessage("");
    if (view !== "open") {
      setSession({ id: sid, token, view });
      return;
    }
    const eventId = String(form.get("event"));
    const room = String(form.get("hall"));
    const window_seconds = Number(form.get("duration"));
    const params = JSON.stringify([eventId, room, window_seconds]);
    if (opening.current?.params !== params) opening.current = { params, operation: crypto.randomUUID() };
    const controller = pending.current = new AbortController();
    setBusy(true);
    try {
      const response = await fetch("v1/events/" + eventId + "/sessions", request(token, controller.signal, {
        room, operation: opening.current.operation, upload_grace_seconds: 45, window_seconds, instant: !review,
      }));
      if (!response.ok) throw Error();
      const { id }: { id: string } = await response.json();
      if (controller.signal.aborted) return;
      opening.current = null;
      pending.current = null;
      setSid(id);
      if (review) setView("moderator");
      setSession({ id, token, view: review ? "moderator" : "board" });
      setBusy(false);
    } catch {
      if (!controller.signal.aborted) leave("Could not open Q&A. Check your token, connection and active room.");
    }
  }

  if (session) return review ? <Dashboard session={session} leave={leave} /> :
    <Board session={session} leave={leave} />;
  return <>
    <Header status={busy ? "Connecting" : "Venue"} leave={busy ? () => leave("") : undefined} />
    <main className="entry">
      <section className="intro">
        {review && <div className="eyebrow">Venue console</div>}
        <h1>Live Q&amp;A</h1>
        <p>{!review ? "Questions appear here as soon as they are transcribed." : open ? "Start a question window for the badges in your room." :
          view === "stage" ? "Show published questions and how many people asked each one." :
          view === "speaker" ? "Read incoming questions at the lectern while the team reviews them." :
          "Review recordings, edit drafts and group similar questions for the audience."}</p>
        {review && location.pathname === "/voice/live" && <div className="desk-links">
          <a href="/fleet">Badge fleet</a><a href="battery">Battery calculator</a>
        </div>}
      </section>
      <form id="login" autoComplete="off" onSubmit={enter}>
        <fieldset disabled={busy}>
          {review && <label>View
            <select id="mode" value={view} onChange={e => { setView(e.target.value as Role | "open"); setMessage(""); }}>
              <option value="stage">Projector · approved only</option>
              <option value="speaker">Speaker · private incoming questions</option>
              <option value="moderator">Moderator · resume session</option>
              <option value="open">Moderator · open Q&amp;A</option>
            </select>
          </label>}
          {open ? <>
            <label>Event ID<input id="event" name="event" pattern={identifier} required /></label>
            <label>Room<input id="hall" name="hall" pattern={identifier} required /></label>
            <label>Accept questions for
              <select id="duration" name="duration">
                <option value="60">1 minute</option>
                <option value="360">6 minutes</option>
                <option value="600">10 minutes</option>
                <option value="1800">30 minutes</option>
                <option value="3600">1 hour</option>
              </select>
            </label>
          </> : <label>Session ID<input id="sid" value={sid} pattern={identifier} required onChange={e => setSid(e.target.value)} /></label>}
          <label>{view === "stage" ? "Screen token" : "Staff token"}
            <input id="key" name="key" type="password" autoComplete="off" required />
          </label>
          {message && <p id="error" role="alert">{message}</p>}
          <button id="enter">{open ? "Open Q&A" : view === "stage" ? "Show questions" :
            view === "speaker" ? "Show private drafts" : "Review questions"}</button>
        </fieldset>
      </form>
    </main>
  </>;
}

function Rehearsal() {
  const [session, setSession] = useState<Connection>();
  const [error, setError] = useState("");
  const pending = useRef<AbortController | null>(null);
  const leave = useCallback((message: string) => {
    setSession(undefined);
    setError(message);
  }, []);
  async function load(replay: boolean) {
    pending.current?.abort();
    const controller = pending.current = new AbortController();
    setSession(undefined);
    setError("");
    try {
      const response = await fetch("practice", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ replay }), signal: controller.signal,
      });
      if (!response.ok) throw Error();
      const room: { id: string; screen: string } = await response.json();
      if (!controller.signal.aborted) setSession({ id: room.id, token: room.screen, view: "stage" });
    } catch {
      if (!controller.signal.aborted) leave("Could not load the rehearsal.");
    }
  }
  useEffect(() => {
    void load(false);
    return () => pending.current?.abort();
  }, []);
  if (!session) return <><Header status="Rehearsal" />
    {error ? <p role="alert">{error} <button onClick={() => load(false)}>Try again</button></p> :
      <p className="empty">Connecting…</p>}</>;
  return <Board session={session} leave={leave} replay={() => load(true)} />;
}

export function Live() {
  return location.pathname.endsWith("/rehearsal") ? <Rehearsal /> : <Venue />;
}
