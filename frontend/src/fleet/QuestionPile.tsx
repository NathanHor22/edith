import { memo, useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { Byline } from "../dashboard/Board";
import type { Group } from "../dashboard/session";
import { deal } from "./scatter";

const outline = <svg className="outline" aria-hidden="true" viewBox="0 0 360 172" preserveAspectRatio="none">
  <path d="M10 5Q150 2 354 4L356 169Q188 165 3 169L5 3L114 5M352 31L358 165L297 169M2 145L4 34" />
  <path d="M324 2L356 3L355 28M15 166L106 170" />
</svg>;

function CardText({ group }: { group: Group }) {
  return <>
    <strong className="author">
      <svg aria-hidden="true" viewBox="0 0 26 24">
        <path d="M2 10v5m5-10-.4 14M12 2l.4 20m5-15v10m5-12 .6 14" />
      </svg>
      <Byline names={group.names ?? ["Guest"]} />
      {group.count > 1 && <small className="frequency">Asked {group.count} times</small>}
    </strong>
    <span dir="auto">{group.text}</span>
  </>;
}

type Grip = { id: number; text: string; startX: number; startY: number; x: number; y: number };

function clamp(v: number, size: number, edge: number) {
  return Math.max(edge / 2, Math.min(size - edge / 2, v)) * 100 / size;
}

function Table({ groups, read }: { groups: Group[]; read: (text: string) => void }) {
  const [compact, setCompact] = useState(() => matchMedia("(max-width: 680px)").matches);
  const [table, setTable] = useState(() => deal(groups, compact));
  const grip = useRef<Grip | null>(null);
  const dragged = useRef(false);
  const [held, setHeld] = useState<string>();
  const [focused, setFocused] = useState<string>();
  const list = useRef<HTMLOListElement>(null);
  const previous = useRef<Group[]>([]);
  const arrival = useRef(-Infinity);
  const latest = groups[0].text;
  if (groups !== table.groups || compact !== table.compact) {
    setTable(deal(groups, compact, table, held ?? focused));
  }

  useLayoutEffect(() => {
    const query = matchMedia("(max-width: 680px)");
    const resize = () => setCompact(query.matches);
    query.addEventListener("change", resize);
    return () => query.removeEventListener("change", resize);
  }, []);

  useLayoutEffect(() => {
    const fresh = !previous.current.some(group => group.text === latest);
    previous.current = groups;
    if (!fresh || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const card = list.current?.querySelector(".current .question");
    const now = performance.now();
    const rapid = now - arrival.current < 350;
    arrival.current = now;
    if (!card || rapid || held || document.querySelector("dialog[open]")) return;
    const side = table.cards[0].x < 50 ? -1 : 1;
    card.animate([
      { transform: "translate(" + side * 34 + "%,-42%) rotate(" + side * 12 + "deg) scale(1.1)", opacity: .2 },
      { transform: "translateY(2%) rotate(-1deg)", offset: .78, opacity: 1 },
      { transform: "none" },
    ], { duration: 330, easing: "cubic-bezier(.18,.72,.37,1)" });
  }, [groups, held, latest, table]);

  function grab(event: PointerEvent<HTMLButtonElement>, text: string, x: number, y: number) {
    if (event.button !== 0 || !event.isPrimary || grip.current) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    dragged.current = false;
    grip.current = { id: event.pointerId, text, x, y, startX: event.clientX, startY: event.clientY };
    setHeld(text);
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const drag = grip.current;
    if (!drag || drag.id !== event.pointerId) return;
    const dx = event.clientX - drag.startX, dy = event.clientY - drag.startY;
    if (!dragged.current && Math.hypot(dx, dy) < 5) return;
    dragged.current = true;
    const rect = list.current!.getBoundingClientRect();
    const paper = event.currentTarget.parentElement!.getBoundingClientRect();
    const x = clamp(drag.x * rect.width / 100 + dx, rect.width, paper.width);
    const y = clamp(drag.y * rect.height / 100 + dy, rect.height, paper.height);
    setTable(last => ({ ...last, cards: last.cards.map(card =>
      card.text === drag.text ? { ...card, x, y } : card) }));
  }

  function release(event: PointerEvent<HTMLButtonElement>) {
    if (grip.current?.id !== event.pointerId) return;
    grip.current = null;
    setHeld(undefined);
  }

  const byText = new Map(groups.map(group => [group.text, group]));
  return <ol id="groups" ref={list} aria-label="Questions on the table">
    {table.cards.map(({ text, x, y, tint, tilt }, index) =>
      <li key={text} className={text === latest ? "current" : "previous"}
        data-held={held === text} data-tint={tint}
        style={{ left: x + "%", top: y + "%", transform: "translate(-50%,-50%) rotate(" + tilt + "deg)",
          zIndex: table.cards.length - index }}>
        <button className="question" aria-haspopup="dialog"
          onFocus={event => { if (event.currentTarget.matches(":focus-visible")) setFocused(text); }}
          onBlur={() => setFocused(undefined)}
          onPointerDown={event => grab(event, text, x, y)} onPointerMove={move}
          onPointerUp={release} onPointerCancel={release} onLostPointerCapture={release}
          onClick={event => { if (!event.detail || !dragged.current) read(text); }}>
          {outline}
          {text === latest && <svg className="rays" aria-hidden="true" viewBox="0 0 35 28">
            <path d="M4 16 6 3M12 18 24 5M17 25l15-4" />
          </svg>}
          <CardText group={byText.get(text)!} />
        </button>
      </li>)}
  </ol>;
}

export const QuestionPile = memo(function QuestionPile({ groups }: { groups: Group[] }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const archive = useRef<HTMLButtonElement>(null);
  const [view, setView] = useState<{ text?: string }>();
  const selected = groups.find(group => group.text === view?.text);
  useLayoutEffect(() => {
    if (view) {
      if (!dialog.current!.open) dialog.current!.showModal();
      dialog.current!.querySelector("button")?.focus({ preventScroll: true });
      dialog.current!.scrollTop = 0;
    }
  }, [view]);

  return <div className="pile">
    <Table groups={groups} read={text => setView({ text })} />
    <div className="announcer" aria-live="polite" aria-atomic="true">
      {groups[0].names?.join(", ")} {groups[0].text} ({groups[0].count})
    </div>
    <button className="open-index control" ref={archive} aria-haspopup="dialog" onClick={() => setView({})}>
      <svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.7" fill="none">
        <path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5" />
      </svg>
      {groups.length === 1 ? "1 question" : "All " + groups.length + " questions"}
    </button>
    <dialog ref={dialog} className="question-index" aria-label={selected ? "Question" : "All questions"}
      onClick={event => { if (event.target === dialog.current) dialog.current.close(); }}
      onClose={() => {
        setView(undefined);
        if (document.activeElement === document.body) archive.current?.focus();
      }}>
      {view && <div className="reader">
        <div className="index-heading">
          {selected ? <button className="control" onClick={() => setView({})}>All questions</button> : <h2>All questions</h2>}
          <button className="control" onClick={() => dialog.current?.close()}>Back to table</button>
        </div>
        {selected ? <article><CardText group={selected} /></article> :
          <ol>
            {groups.map(group => <li key={group.text}>
              <button onClick={() => setView({ text: group.text })}><CardText group={group} /></button>
            </li>)}
          </ol>}
      </div>}
    </dialog>
  </div>;
});
