import { useCallback, useEffect, useRef, useState } from "react";
import type { Desk, Operator } from "./transport";
import { QuestionPile } from "./QuestionPile";

import { Programme, Running, type Plan } from "./Programme";

type Room = {
  programme: Plan;
  open: boolean; held: boolean; processing: number; connected: number; waiting: number; state: string; revision: number;
  loading: boolean; preference: "live" | "board"; board_available: boolean; mode: "board" | "live" | "mixed" | "closed";
  error: string; cards: {text: string; count: number; names?:string[]}[];
};

type Props = {desk: Desk; operator: Operator; manage: () => void; demo?: boolean; onExit?: () => void};

export function StageBoard({desk, operator, manage, demo, onExit}: Props) {
  const [room, setRoom] = useState<Room>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const revision = useRef(0);
  const serial = useRef(0);
  const command = useCallback(async (action = "status") => {
    const seq = ++serial.current;
    if (action !== "status") setBusy(true);
    try {
      const response = await desk.stage(operator, AbortSignal.timeout(3500), {action, revision: revision.current});
      if (response.status === 503) throw Error("Check the PC audio output and try again.");
      if (response.status === 409 && action === "open_board") throw Error("Check badge names and local transcription.");
      if (!response.ok) throw Error("Room unavailable. Check the badge connection.");
      const next: Room = await response.json();
      if (seq !== serial.current) return;
      revision.current = next.revision;
      setRoom(next);
      setError(old => action !== "status" || old.startsWith("Connection") ? "" : old);
    } catch (e) {
      if (seq === serial.current) setError(action === "status" ? "Connection lost. Retrying…" :
        e instanceof Error ? e.message : "Check the room.");
    } finally {
      if (action !== "status") setBusy(false);
    }
  }, [desk, operator]);
  useEffect(() => {
    if (busy) return;
    let done = false;
    let timer: number;
    const poll = async () => {
      await command();
      if (!done) timer = window.setTimeout(poll, 500);
    };
    void poll();
    return () => { done = true; clearTimeout(timer); };
  }, [busy, command]);

  const live = room?.state === "Live";
  const board = room?.open ? room.mode === "board" : room?.preference === "board";
  const cards = room?.cards.slice().reverse().map(card => ({...card, names: card.names ?? ["Anonymous"]})) ?? [];
  const status = error || room?.error || (!room ? "Connecting\u2026" : !room.connected ?
    (demo ? "Include a badge to begin" : "Waiting for a wireless badge") : room.held ? "No more requests \u00b7 Extend to reopen" :
    !room.open ? board ?
      room.loading ? "Loading local transcription\u2026" : !room.board_available ? "Local transcription is unavailable" :
      "Questions appear here with the attendee\u2019s name" :
      demo ? "Virtual badges \u00b7 No live audio" : "One microphone at a time \u00b7 60 seconds each" :
    board ? (room.processing ? room.processing + " processing" : "Question board open") :
    room.state + " \u00b7 " + room.waiting + " waiting");
  return <div className="host stage" data-live={live} data-filled={!!cards.length}>
    <header>
      <h1 className="brand"><i aria-hidden="true" />EDITH</h1>
      <span className="room-title">{demo ? "Sample event" : "Audience Q&A"}</span>
      {onExit && (demo || !room?.open) && <button className="control" onClick={onExit}>{demo ? "Exit sample" : "Disconnect"}</button>}
      {room && <Programme desk={desk} operator={operator} plan={room.programme} locked={room.open} />}
      <button className="control" id="manage" onClick={manage}>Badges <b>{room?.connected ?? 0} ready</b></button>
      {room?.open && <>
        {!board && <button className="control silence" onClick={() => command("mute")}>Mute</button>}
        {!room.held && room.state === "Answering" && <button className="control proceed" disabled={busy}
          onClick={() => command("next")}>Next</button>}
        <button className="control" onClick={() => command("close")}>End Q&amp;A</button>
      </>}
    </header>
    <main id="display" aria-label="Audience questions">
      <section className="spotlight">
        {cards.length ? <>
          <div className="round-cue" role="status">{status}</div>
          <QuestionPile groups={cards} remaining={null} connected={!error} />
        </> : <div className="stage-center">
          {room && <Running plan={room.programme} />}
          <div aria-hidden="true" className="stage-wave">
            {[12,26,42,23,55,78,36,60,25,40,18,10].map((height, i) =>
              <i key={i} style={{height}} />)}
          </div>
          <h2>{!room?.open ? "Ready for questions?" : live ? "Mic is live" : room.held ? "Wrapping up" :
            room.state === "Answering" ? "Answering" : room.state === "Your turn" ? "Calling next speaker" : "Ask away"}</h2>
          <p role="status">{status}</p>
          {!room?.open && <>
            <div className="stage-modes" role="group" aria-label="Question mode">
              <button disabled={busy} aria-pressed={!board} onClick={() => command("choose_live")}>Live mic</button>
              <button disabled={busy || !room?.board_available} aria-pressed={board} title={room?.board_available ? undefined : "Requires local transcription"} onClick={() => command("choose_board")}>Question board</button>
            </div>
            <button className="control proceed" disabled={!room?.connected || busy || (board && !room?.board_available)}
              onClick={() => command(board ? "open_board" : "open_live")}>Start Q&amp;A</button>
          </>}
        </div>}
      </section>
    </main>
  </div>;
}
