import { useEffect, useState } from "react";
import { QuestionPile } from "./QuestionPile";
import { useStream, type Connection, type Frame } from "../dashboard/session";
import { voiceMark } from "./VoiceMark";

type Props = {
  session?: Connection;
  leave: (reason: string) => void;
  start: () => void;
  manage: () => void;
  ready: number;
  wired: boolean;
  reader?: "loading" | "ready" | "failed";
  available: number;
  assigned: number;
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

const speak = <>Press <kbd>+</kbd> on your badge to speak. Press <kbd>+</kbd> again to send.</>;

function prompt(frame: Frame | undefined, live: number, grace: number,
  { unavailable, ready, wired, available, assigned, reserved }: Props) {
  const capture = frame?.capture;
  if (capture?.recording && live) return {
    title: capture.recording === 1 ? "Recording your question" : capture.recording + " badges recording",
    hint: <>Press <kbd>+</kbd> to send or <kbd>−</kbd> to cancel.</>,
  };
  if (capture?.sending) return { title: "Receiving audio", hint: "Keep the badge connected while it sends." };
  if (frame?.transcribing) return { title: "Transcribing…", hint: "The question will appear here automatically." };
  if (live) {
    if (capture?.retry) return { title: "Try again", hint: <>Hold the badge closer. Press <kbd>+</kbd> to retry.</> };
    if (wired && frame?.published && !capture?.invited && ready === 1) {
      return { title: "Question received", hint: "One question per badge this round." };
    }
    if (!ready) return { title: "No badges connected", hint: "Check the connection in Badges." };
    return { title: "Ask a question", hint: speak };
  }
  if (grace || reserved === "active") return {
    title: "Questions closed", hint: "Questions already sent can still appear.",
  };
  if (reserved === "busy") return { title: "Room in use", hint: "Choose a different room in Badges." };
  if (unavailable) {
    if (wired && available) return { title: available === 1 ? "Badge detected" : "Badges detected",
      hint: "Add a badge and choose the name to show above its questions." };
    if (wired && !assigned) return { title: "Connect a badge", hint: "Plug an EDITH badge into this computer by USB." };
    if (wired) return { title: "No badges ready", hint: "Check the USB cable or add a badge back to Q&A." };
    return { title: "Q&A unavailable", hint: unavailable };
  }
  if (frame) return {
    title: frame.published ? "Round complete" : "No questions this round",
    hint: frame.published ? "Starting another round clears this table." : "Invite your audience to ask again.",
  };
  return {
    title: ready === 1 ? "1 badge ready" : ready + " badges ready",
    hint: "Starting Q&A alerts the badges. Guests have 60 seconds to ask. Questions appear here with names.",
  };
}

export function HostBoard(props: Props) {
  const { session, leave, start, manage, ready, task, reserved, unavailable, message, available } = props;
  const { frame, status, synced } = useStream(session, leave);
  const { live, grace } = useWindow(frame, synced);
  const linking = !!session && status !== "Live";
  const warming = props.reader === "loading";
  const failed = props.reader === "failed";
  const pending = task === "start" || (reserved === "active" && !frame);
  const groups = frame?.groups;
  const filled = !!groups?.length;
  const busy = !!(frame?.transcribing || frame?.capture?.sending || frame?.capture?.recording);
  const setup = !warming && !failed && !grace && !linking && !pending && (!!unavailable || reserved === "busy");
  const { title, hint } = warming ? { title: "Getting ready", hint: "Loading local transcription. You can add badges now." } :
    failed ? { title: "Transcription unavailable", hint: "Check the local model and restart EDITH." } :
    linking ? { title: status + "…", hint: "Waiting for the question board." } :
    pending ? { title: "Opening Q&A…", hint: "Inviting the badges." } : prompt(frame, live, grace, props);
  const action = setup ? (available ? "Add badges" : "Manage badges") : frame ? "Start next round" : "Start Q&A";
  const counting = !!grace && !linking;
  const cue = linking || pending || busy || (live && frame?.capture?.retry)
    ? title : live ? hint : grace ? "Questions closed. Finishing uploads…" : unavailable || hint;
  const control = <div className="round-action">
    <button className="control" type="button" id={setup ? "setup" : "start"}
      onClick={setup ? manage : start} aria-haspopup={setup ? "dialog" : undefined}
      aria-controls={setup ? "fleet-panel" : undefined}
      disabled={warming || failed || !!task || counting || linking || pending || (!setup && (!!reserved || !!unavailable || busy))}
      data-active={!!live} data-counting={counting}>
      {counting ? <>
        {live ? "Q&A open" : "Next round in"}
        <span role="timer" aria-live="off">{live || grace}s</span>
      </> : warming ? "Loading…" : linking ? status : pending ? "Starting…" : <>
        {!setup && <svg aria-hidden="true" viewBox="0 0 16 16"><path fill="currentColor"
          d="M3 2Q3 1 4.2 1.5l10 5.6q1 .9 0 1.8l-10 5.6Q3 15 3 14Z" /></svg>}
        {action}
      </>}
    </button>
  </div>;
  return <div className="host" data-working={busy} data-live={!!live} data-filled={filled}>
    <svg className="grain" aria-hidden="true">
      <filter id="felt"><feTurbulence type="fractalNoise" baseFrequency=".79" numOctaves="3" stitchTiles="stitch" /></filter>
      <rect width="100%" height="100%" filter="url(#felt)" />
    </svg>
    <header>
      <h1 className="brand"><i aria-hidden="true" />EDITH</h1>
      <span className="room-title">Audience Q&amp;A</span>
      {!setup && <button className="control" id="manage" aria-label={"Badges, " + ready + " ready"} onClick={manage}
        aria-haspopup="dialog" aria-controls="fleet-panel">
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
          <rect x="4" y="5" width="16" height="16" rx="3" />
          <path d="M9 3h6v4H9zM8 17c0-3 8-3 8 0" />
          <circle cx="12" cy="11" r="1.6" />
        </svg>
        <span>Badges</span>{(filled || live > 0) && <b>{ready} ready</b>}
      </button>}
      {filled && control}
    </header>
    <main id="display" aria-label="Audience questions">
      <section className="spotlight">
        {filled ? <>
          <div className="round-cue" role="status">{message || cue}</div>
          <QuestionPile key={session?.id} groups={groups} remaining={live} connected={!linking} />
        </> : <div className="invitation">
          {voiceMark}
          <div className="waiting" role="status" aria-atomic="true">
            <h2>{title}</h2>
            <p>{message || hint}</p>
          </div>
          {control}
        </div>}
      </section>
    </main>
  </div>;
}
