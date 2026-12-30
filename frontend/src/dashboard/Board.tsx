import { useEffect, useState } from "react";
import { useStream, type Connection } from "./session";

type Props = {
  session: Connection;
  leave: (message: string) => void;
  replay?: () => void;
};

export function Board({ session, leave, replay }: Props) {
  const { frame, status, synced } = useStream(session, leave);
  const [closed, setClosed] = useState(false);
  useEffect(() => {
    if (!frame || replay) return;
    const remaining = (frame.deadline - frame.now) * 1000 - (performance.now() - synced);
    if (remaining <= 0) {
      setClosed(true);
      return;
    }
    const timer = window.setTimeout(() => setClosed(true), remaining);
    return () => clearTimeout(timer);
  }, [frame, synced, replay]);

  const questions = frame?.groups ?? [];
  const working = !!frame?.transcribing;
  const state = status !== "Live" ? status : working ? "Transcribing…" :
    replay ? "Rehearsal" : closed ? "Closed" : "Live";
  return <div className="board">
    <header>
      <b className="brand"><i aria-hidden="true" />EDITH</b>
      <h1>Live Q&amp;A</h1>
      <span id="status" role="status" data-state={status === "Live" && (!closed || working) ? "live" : ""}>
        {state}
      </span>
      {replay && <button className="replay" onClick={replay} disabled={working}>Replay</button>}
      {closed && !working && session.view === "board" &&
        <button onClick={() => leave("")}>New Q&amp;A</button>}
    </header>
    {frame && <main id="display" aria-label="Audience questions">
      {!questions.length && <div className="waiting">
        <div className="voice-mark" aria-hidden="true"><i /><i /><i /><i /><i /></div>
        <p>{working ? "Transcribing your question…" : closed ? "Q&A has ended" : "Ask a question"}</p>
        {!working && !closed && <span>Press + on your badge and speak.</span>}
      </div>}
      <ol id="groups" aria-live="polite" aria-relevant="additions text">
        {questions.map(group => <li className="question" key={group.text}>
          <span>{group.text}</span>
          {group.count > 1 && <b aria-label={group.count + " people asked"}>×{group.count}</b>}
        </li>)}
      </ol>
    </main>}
  </div>;
}
