import { memo, useEffect, useState } from "react";
import { Byline } from "../dashboard/Board";
import { useStream, type Connection, type Frame, type Group } from "../dashboard/session";
import { voiceMark } from "./VoiceMark";

type Props = {
  session?: Connection;
  leave: (reason: string) => void;
  start: () => void;
  manage: () => void;
  ready: number;
  message: string;
  unavailable: string;
  task?: "badge" | "start";
  reserved?: "busy" | "active";
};

// Use the venue clock for both the question window and the upload grace period.
// A late wake from a suspended tab must not extend either one.
function useWindow(frame: Frame | undefined, synced: number) {
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!frame) return;
    let timer: number | undefined;
    function tick() {
      const time = performance.now();
      setNow(time);
      if (time < end) timer = window.setTimeout(tick, Math.min(1000, end - time));
    }
    const end = synced + (frame.finish - frame.now) * 1000;
    tick();
    return () => clearTimeout(timer);
  }, [frame, synced]);
  if (!frame) return { live: 0, grace: 0 };
  const time = frame.now + Math.max(0, now - synced) / 1000;
  const left = (until: number) => Math.max(0, Math.ceil(until - time));
  return { live: left(frame.deadline), grace: left(frame.finish) };
}

const Question = memo(function Question({ group }: { group: Group }) {
  return <div className="question" data-long={group.text.length > 95}>
    <div className="author">
      <Byline names={group.names ?? ["Guest"]} />
      {group.count > 1 && <small className="frequency">Asked {group.count} times</small>}
    </div>
    <span dir="auto">{group.text}</span>
  </div>;
});

export function HostBoard({ session, leave, start, manage, ready, task, reserved, unavailable, message }: Props) {
  const { frame, status, synced } = useStream(session, leave);
  const { live, grace } = useWindow(frame, synced);
  const [latest, ...earlier] = frame?.groups ?? [];
  const working = !!frame?.transcribing;
  const linking = !!session && status !== "Live";
  const disabled = !!(unavailable || task || reserved || grace || linking);
  const label = linking ? status : live ? "Live" : grace ? "Closing" :
    reserved === "busy" ? "Room busy" : reserved ? "Connecting" : task === "start" ? "Starting…" : "Start Q&A";
  const note = message || (linking ? "Connecting to the board…" : working ? "Transcribing…" :
    !live && grace ? "Finishing uploads…" : !live ? unavailable : "");
  return <div className="host" data-working={working} data-live={!!live}>
    <header>
      <h1 className="brand"><i aria-hidden="true" />EDITH</h1>
      <button id="manage" aria-label={"Badges, " + ready + " ready"} onClick={manage} aria-haspopup="dialog" aria-controls="fleet-panel">
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
          <rect x="4" y="5" width="16" height="16" rx="3" />
          <path d="M9 3h6v4H9zM8 17c0-3 8-3 8 0" />
          <circle cx="12" cy="11" r="1.6" />
        </svg>
        <span>Badges</span> <b>{ready} ready</b>
      </button>
      <button id="start" disabled={disabled} onClick={start} data-active={!!live}>
        {label === "Start Q&A" && <svg aria-hidden="true" viewBox="0 0 16 16">
          <path d="M3 2Q3 1 4.2 1.5l10 5.6q1 .9 0 1.8l-10 5.6Q3 15 3 14Z" fill="currentColor" />
        </svg>}
        {label}
        {!linking && grace > 0 && <span role="timer" aria-live="off">{live || grace}s</span>}
      </button>
    </header>
    <main id="display" aria-label="Audience questions">
      <section className="spotlight">
        {voiceMark}
        <div className="current" aria-live="polite" aria-atomic="true">
          {latest ? <Question key={latest.text} group={latest} /> :
            <div className="waiting">
              <h2>{live ? "Ask a question" : frame ? "Q&A closed" : "Audience Q&A"}</h2>
              {!note && (live ? <p>Press <kbd>+</kbd> on your badge to speak. Press <kbd>+</kbd> again to send.</p> :
                <p>Wait for your badge to show <strong>Open</strong>.</p>)}
            </div>}
        </div>
        {note && <p className="notice" role="status">{note}</p>}
      </section>
      {earlier.length > 0 && <ol id="groups" aria-label="Earlier questions">
        {earlier.map(group => <li key={group.text}><Question group={group} /></li>)}
      </ol>}
    </main>
  </div>;
}
