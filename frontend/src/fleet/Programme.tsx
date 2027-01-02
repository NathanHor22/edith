import { useRef, useState } from "react";
import type { Desk, Operator } from "./transport";

type Row = { start: number; end: number; title: string; speaker: string; room: string; code: string; kind: string };
type Slot = Row & { startLive: number; endLive: number; conflict: boolean; finished: number | null };
export type Plan = { version: number; now: number; date?: string; index: number; running: boolean; offset: number; items: Slot[] };
type Draft = { rows: Row[]; estimated: boolean; omitted: number; version: number;
  luma?: { day: string; offset: number; single: boolean; hours: string } };
const pad = (n: number) => String(n).padStart(2, "0");
const display = (m: number) => pad(Math.floor(m / 60)) + ":" + pad(m % 60);
const wall = (t: number, offset: number) => display((Math.floor(t / 60) + offset) % 1440);
const localDay = () => new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,10);
const dayAt = (offset: number) => new Date(Date.now()+offset*60000).toISOString().slice(0,10);

export function Programme({desk, operator, plan, locked, pending}: {
  desk: Desk; operator: Operator; plan: Plan; locked: boolean; pending: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [source, setSource] = useState("");
  const [day, setDay] = useState(localDay);
  const [draft, setDraft] = useState<Draft>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState(false);
  const [offset, setOffset] = useState(-new Date().getTimezoneOffset());
  const current = plan.items[plan.index];
  const importing = !plan.version || edit;

  async function send(action: string, file?: File) {
    setBusy(true);
    setError("");
    try {
      const body: Record<string, unknown> = {action, version: plan.version};
      if (action === "preview") {
        if (file && file.size > 4194304) throw Error("Select a document under 4 MB.");
        if (file) {
          const reader = new FileReader();
          body.name = file.name;
          body.text = await new Promise<string>((resolve, reject) => {
            reader.onload = () => resolve(String(reader.result).split(",")[1]);
            reader.onerror = () => reject(Error("Could not read the document."));
            reader.readAsDataURL(file);
          });
        } else body.text = source;
      } else if (action === "programme" && draft) {
        Object.assign(body, {day, offset, version: draft.version, text: draft.rows.map(row =>
          display(row.start) + "-" + display(row.end) + " " +
          [row.title, row.speaker, row.room, row.code, row.kind].join(" | ")).join("\n")});
      }
      const res = await desk.stage(operator, AbortSignal.timeout(9000), body);
      if (action === "finish" && res.status === 409 && (await res.json()).error?.code === "questions_pending")
        throw Error("Wait for the last questions to finish.");
      if (!res.ok) throw Error(res.status === 409 ? "The schedule changed. Review the current session." :
        "Check the times and badge codes. If a page or file has no agenda, paste the timed sessions.");
      if (action === "preview") {
        const next: Draft = await res.json();
        if (next.luma) {
          const {day, offset} = next.luma;
          setDay(day < dayAt(offset) ? "" : day);
          setOffset(offset);
        } else {
          setDay(plan.date || localDay());
          setOffset(plan.date ? plan.offset : -new Date().getTimezoneOffset());
        }
        setDraft(next);
      } else if (action === "programme") {
        setDraft(undefined);
        setSource("");
        setEdit(false);
        dialog.current?.close();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to update the programme.");
    } finally {
      setBusy(false);
    }
  }

  return <>
    <button className="control" onClick={() => dialog.current?.showModal()}>Agenda</button>
    <dialog className="programme" ref={dialog} aria-label="Event programme">
      <div className="plan-top"><h2>{importing ? "Set up the day" : "Running order"}</h2>
        <button onClick={() => dialog.current?.close()}>Done</button></div>
      {error && <p role="alert">{error}</p>}
      {importing ? <>
        {!draft ? <>
          <p>Paste a Luma link or one session per line. Use local event times.</p>
          <textarea rows={7} value={source} aria-label="Event agenda" placeholder={"9am Opening\n9.30am Nathan Hor - Building wearables\n10:15-10:30 Coffee break"}
            onChange={e => setSource(e.target.value)} />
          <div className="plan-actions">
            <button disabled={busy || !source.trim()} onClick={() => send("preview")}>Preview</button>
            <label>Or choose a document <input type="file" disabled={busy} accept=".txt,.pdf,.xlsx,.docx,.csv,.jpg,.jpeg,.png"
              onChange={e => { const file = e.currentTarget.files?.[0]; if (file) void send("preview", file); e.currentTarget.value = ""; }} /></label>
            {edit && <button onClick={() => setEdit(false)}>Cancel</button>}
          </div>
        </> : <>
          {draft.luma && <div role="status">
            <strong>Luma · {draft.luma.day} · {draft.luma.hours}</strong>
            {draft.luma.single && <p>No timed agenda found. This is one editable session using the event hours.
              Check the date against the description, or go back to paste individual sessions.</p>}
            {draft.luma.day < dayAt(draft.luma.offset) && <p>This event is in the past. Choose a date before syncing.</p>}
          </div>}
          <div className="plan-actions">
            <label>Event date <input type="date" value={day} onChange={e => setDay(e.target.value)} /></label>
            {draft.luma && <button onClick={() => setDay(dayAt(offset))}>Use today</button>}
            <label>UTC offset <select value={offset} onChange={e => setOffset(Number(e.target.value))}>
              {Array.from({length:105}, (_, i) => i*15-720).map(v =>
                <option key={v} value={v}>{v < 0 ? "−" : "+"}{display(Math.abs(v))}</option>)}
            </select></label>
          </div>
          <p>{draft.rows.length} {draft.rows.length === 1 ? "session" : "sessions"} · {draft.omitted} untimed lines skipped. {draft.estimated && "Check the estimated last end time. "}
            Leave a badge code blank for desk control.</p>
          {draft.rows.map((row, i) => {
            const update = (value: Partial<Row>) => setDraft({...draft, rows:draft.rows.map((r,j) => i === j ? {...r,...value} : r)});
            return <fieldset className="plan-row" key={i}><legend>Session {i+1}</legend>
              {(["start","end"] as const).map(k => <label key={k}>{k}<input type="time" value={display(row[k])}
                onChange={e => {if (e.target.value) update({[k]:e.target.valueAsNumber/60000});}} /></label>)}
              {(["title","speaker","room","code"] as const).map(k => <label key={k}>{k}
                <input value={row[k]} placeholder={k === "code" ? "Badge ID" : ""} onChange={e => update({[k]:e.target.value})}/></label>)}
              <label>Type <select value={row.kind} onChange={e => update({kind:e.target.value})}>
                <option value="talk">Talk</option><option value="break">Break</option>
                <option value="qa">Q&amp;A</option><option value="fixed">Fixed</option>
              </select></label>
            </fieldset>;
          })}
          <div className="plan-actions">
            <button disabled={busy || locked || !day} onClick={() => send("programme")}>Save and sync</button>
            <button onClick={() => setDraft(undefined)}>Back</button>
          </div>
        </>}
      </> : <>
        {current && <div className="plan-actions">
          <strong>{current.title}</strong>
          {plan.running ? <>
            <button disabled={busy} onClick={() => send("extend")}>+5 min</button>
            <button disabled={busy || pending} onClick={() => send("finish")}>{pending ? "Questions in progress" : "End session"}</button>
          </> : <button disabled={busy || locked} onClick={() => send("begin")}>Start session</button>}
        </div>}
        {plan.items.map((row,i) => <div key={i} className="plan-slot" data-current={i === plan.index}>
          <time>{wall(row.startLive,plan.offset)} – {wall(row.endLive,plan.offset)}</time>
          <strong>{row.title}</strong><span>{[row.speaker, row.room].filter(Boolean).join(" · ")}</span>
          {row.conflict && <b role="alert">Fixed start at {wall(row.start,plan.offset)} at risk</b>}
        </div>)}
        {!plan.running && !locked && <button onClick={() => setEdit(true)}>Replace agenda</button>}
      </>}
    </dialog>
  </>;
}

export function Running({plan}: {plan: Plan}) {
  const item = plan.items[plan.index];
  if (!item) return null;
  const left = item.endLive - plan.now;
  const n = Math.abs(left);
  const risk = plan.items.slice(plan.index).find(row => row.conflict);
  return <div className="running">
    <span>{plan.running ? "Now" : "Up next"} · {item.title}</span>
    <strong data-late={plan.running && left <= 0}>
      {plan.running ? (left < 0 ? "+" : "") + pad(Math.floor(n/60))+":"+pad(n%60) : wall(item.startLive, plan.offset)}
    </strong>
    {risk && <small>Check fixed time for {risk.title}</small>}
  </div>;
}
