import { useEffect, useState } from "react";
import { useStream, type Connection, type Group } from "./session";

type Props = {
  session?: Connection;
  leave: (message: string) => void;
  replay?: () => void;
  error?: string;
  manage?: () => void;
};

// The microphone and level bars share one LED grid. This is a transcription
// indicator only. The board never requests the badge's audio or microphone.
const levels = [1, 2, 4, 7, 4, 2, 5, 9, 12, 8, 5, 3, 4, 6, 4, 2, 1];
const signal = <svg className="signal" viewBox="0 0 560 360" aria-hidden="true">
  <defs>
    <pattern id="led" width="10" height="10" patternUnits="userSpaceOnUse">
      <circle cx="5" cy="5" r="3.65" fill="white" />
    </pattern>
    <mask id="matrix"><rect width="560" height="360" fill="url(#led)" /></mask>
    <linearGradient id="ember" x2="0" y2="1">
      <stop stopColor="#ffb36b" /><stop offset=".5" stopColor="#ff763f" /><stop offset="1" stopColor="#fa4c2b" />
    </linearGradient>
  </defs>
  <g mask="url(#matrix)" fill="url(#ember)">
    <path fillRule="evenodd" d="M220 80a60 60 0 0 1 120 0v110a60 60 0 0 1-120 0Z
      M220 90h40v12h-40ZM300 90h40v12h-40ZM220 130h40v12h-40ZM300 130h40v12h-40Z
      M220 170h40v12h-40ZM300 170h40v12h-40Z" />
    <path d="M180 160h20v30a80 80 0 0 0 160 0v-30h20v30a100 100 0 0 1-90 100v30h50v20H220v-20h50v-30a100 100 0 0 1-90-100Z" />
    {[1, -1].map(side => <g key={side}>
      {levels.map((height, i) => <rect className="level" key={i}
        x={side === 1 ? i * 10 : 550 - i * 10} y={180 - height * 10}
        width="10" height={height * 20} />)}
    </g>)}
  </g>
</svg>;

function Frequency({ count }: { count: number }) {
  return <div className="frequency" key={count}>
    {count === 1 ? "Asked once" : <>Asked <b>{count}</b> times</>}
  </div>;
}

function LatestQuestion({ question }: { question: Group }) {
  return <div className={question.text.length > 90 ? "question long" : "question"}>
    <div className="caption">
      <h2>Latest question</h2>
      <Frequency count={question.count} />
    </div>
    <span key={question.text} dir="auto">{question.text}</span>
  </div>;
}

export function Board({ session, leave, replay, error, manage }: Props) {
  const { frame, status, synced } = useStream(session, leave);
  const [remaining, setRemaining] = useState<number>();
  const timed = !!manage;
  useEffect(() => {
    if (!frame || replay) return;
    const end = synced + (frame.deadline - frame.now) * 1000;
    let timer: number | undefined;
    function tick() {
      const ms = Math.max(0, end - performance.now());
      const seconds = Math.ceil(ms / 1000);
      setRemaining(seconds);
      if (ms > 0) timer = window.setTimeout(tick, timed ? ms - (seconds - 1) * 1000 : ms);
    }
    tick();
    return () => clearTimeout(timer);
  }, [frame, synced, replay, timed]);
  const closed = remaining === 0;

  // The server already moves a repeated question to the front.
  const [latest, ...earlier] = frame?.groups ?? [];
  const working = !!frame?.transcribing;
  const state = error ? "Offline" : status !== "Live" ? status : replay ? "Rehearsal" :
    working ? "Transcribing…" : closed ? "Closed" : "Live";
  const busy = !error && (!frame || working);
  return <div className="board" data-working={status === "Live" && working}>
    <header>
      <b className="brand"><i aria-hidden="true" />EDITH</b>
      <h1>Live Q&amp;A</h1>
      <span id="status" role="status" data-state={status === "Live" && (!closed || working) ? "live" : "stale"}>
        {state}
        {timed && state === "Live" && remaining !== undefined &&
          <span role="timer" aria-live="off">{remaining}s</span>}
      </span>
      {replay && <button className="replay" aria-disabled={busy} onClick={busy ? undefined : replay}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
          <path d="M4 4v6h6M4 10a8.2 8.2 0 1 1 .6 5" />
        </svg>
        {error ? "Try again" : working ? "Playing…" : "Replay"}
      </button>}
      {manage && <button onClick={manage}>Badges</button>}
      {!manage && closed && !working && session?.view === "board" &&
        <button onClick={() => leave("")}>New Q&amp;A</button>}
    </header>
    <main id={frame ? "display" : undefined} aria-label="Audience questions">
      <section className="spotlight">
        <div className="current" aria-live="polite" aria-atomic="true">
          {latest && <LatestQuestion question={latest} />}
          {error && <p role="alert">{error}</p>}
          {frame && !latest && replay && <p>{working ? "Transcribing…" : "No questions came through"}</p>}
          {frame && !latest && !replay && <div className="waiting">
            <p>{closed ? "Q&A has ended" : "Ask a question"}</p>
            {!closed && (manage ? <div>Press <kbd>+</kbd> on your badge. Speak when you see <strong>Recording</strong>.
              {" "}Press <kbd>+</kbd> again to send.</div> : <div>Press <kbd>+</kbd> on your badge and speak.</div>)}
          </div>}
        </div>
        {signal}
      </section>
      {earlier.length > 0 && <section className="earlier">
        <h2>Earlier questions</h2>
        <ol id="groups">
          {earlier.map(group => <li className="question" key={group.text}>
            <span dir="auto">{group.text}</span>
            <Frequency count={group.count} />
          </li>)}
        </ol>
      </section>}
    </main>
  </div>;
}
