import { memo, useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { defaultRangeExtractor, useVirtualizer } from "@tanstack/react-virtual";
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

function Table({ groups, read, reading }: { groups: Group[]; read: (text: string) => void; reading?: string }) {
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
    setTable(deal(groups, compact, table, held ?? focused ?? reading));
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

  const byText = useMemo(() => new Map(groups.map(group => [group.text, group])), [groups]);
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

// Keep the focused row mounted across scroll and live prepends. The list is a
// single tab stop, with arrow keys and Home/End to reach all search results.
function QuestionList({ matches, origin, read }: {
  matches: Group[]; origin?: string; read: (text: string) => void;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const [picked, pick] = useState(origin);
  const focusNext = useRef(false);
  const index = Math.max(0, matches.findIndex(group => group.text === picked));
  const list = useVirtualizer({
    count: matches.length, getScrollElement: () => viewport.current,
    initialRect: { width: 800, height: 600 }, estimateSize: () => 112,
    overscan: 5, anchorTo: "end", getItemKey: i => matches[i].text,
    rangeExtractor(range) {
      const rows = defaultRangeExtractor(range);
      if (!rows.includes(index)) rows.push(index);
      return rows.sort((a, b) => a - b);
    },
  });
  useLayoutEffect(() => {
    if (!focusNext.current) return;
    focusNext.current = false;
    list.scrollToIndex(index, { align: "auto" });
    viewport.current?.querySelector<HTMLButtonElement>("button[tabindex='0']")?.focus({ preventScroll: true });
  }, [picked, index, list]);
  return <div className="results" ref={viewport}>
    <ol aria-label="Matching questions" style={{ height: list.getTotalSize() }}>
      {list.getVirtualItems().map(row => {
        const i = row.index, group = matches[i];
        return <li key={row.key} data-index={i} ref={list.measureElement}
          aria-posinset={i + 1} aria-setsize={matches.length}
          style={{ transform: "translateY(" + row.start + "px)" }}>
          <button tabIndex={i === index ? 0 : -1} data-return={origin === group.text || undefined}
            onFocus={() => pick(group.text)} onClick={() => read(group.text)}
            onKeyDown={event => {
              const next = event.key === "End" ? matches.length - 1 : event.key === "Home" ? 0 :
                event.key === "ArrowDown" ? i + 1 : event.key === "ArrowUp" ? i - 1 : undefined;
              if (next === undefined) return;
              event.preventDefault();
              if (next !== i && matches[next]) {
                focusNext.current = true;
                pick(matches[next].text);
              }
            }}><CardText group={group} /></button>
        </li>;
      })}
    </ol>
  </div>;
}

type PileProps = { groups: Group[]; remaining: number | null; connected: boolean };

export const QuestionPile = memo(function QuestionPile({ groups, remaining, connected }: PileProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const archive = useRef<HTMLButtonElement>(null);
  const [view, setView] = useState<{ text?: string }>();
  const [search, setSearch] = useState("");
  const back = useRef<HTMLButtonElement>(null);
  const origin = useRef<string>(undefined);
  const current = groups.findIndex(group => group.text === view?.text);
  const selected = groups[current];
  const many = groups.length > 1;

  // Keep the selected wording through live updates. Only a deliberate navigation
  // changes the page, scroll position or focus inside the reader.
  useLayoutEffect(() => {
    if (!view) return;
    const panel = dialog.current!;
    panel.scrollTop = 0;
    const item = panel.querySelector<HTMLButtonElement>("button[data-return]");
    if (!view.text && item) {
      item.focus({ preventScroll: true });
      item.scrollIntoView({ block: "center" });
    } else if (!panel.querySelector(".paging button:focus:enabled")) {
      back.current?.focus({ preventScroll: true });
    }
  }, [view]);

  function show(text?: string) {
    // Give the virtualizer a measurable viewport on its first layout, even
    // in background WebViews where ResizeObserver can be suspended.
    if (!dialog.current?.open) dialog.current?.showModal();
    if (text) origin.current = text;
    setView({ text });
  }

  const query = search.trim().toLowerCase();
  const matches = !view || selected || !query ? groups : groups.filter(group =>
    group.text.toLowerCase().includes(query) || group.names?.some(name => name.toLowerCase().includes(query)));
  return <div className="pile">
    <Table groups={groups} read={show} reading={view?.text} />
    <div className="announcer" aria-live="polite" aria-atomic="true">
      {groups[0].names?.join(", ")} {groups[0].text} ({groups[0].count})
    </div>
    <div className="pile-tools">
      <span>{many && <><span className="mouse">Click</span><span className="touch">Tap</span> a card to read. </>}Drag to move.</span>
      <button className="open-index control" ref={archive} aria-haspopup="dialog" onClick={() => show(many ? undefined : groups[0].text)}>
        <svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.7" fill="none">
          <path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5" />
        </svg>
        {many ? "All " + groups.length + " questions" : "Read question"}
      </button>
    </div>
    <dialog ref={dialog} className="question-index" aria-label={selected ? "Question" : "All questions"}
      onKeyDown={event => {
        if (!selected || event.metaKey || event.ctrlKey || event.altKey) return;
        if (event.key === "ArrowLeft" && current > 0) show(groups[current - 1].text);
        if (event.key === "ArrowRight" && current + 1 < groups.length) show(groups[current + 1].text);
      }}
      onClick={event => { if (event.target === dialog.current) dialog.current.close(); }}
      onClose={() => {
        setView(undefined);
        origin.current = undefined;
        setSearch("");
        if (document.activeElement === document.body) archive.current?.focus();
      }}>
      {view && <div className="reader">
        <div className="index-heading">
          {selected && many ? <button className="control" onClick={() => show()}>All questions</button> :
            <h2>{selected ? "Question" : "All questions"}</h2>}
          <span className="reader-clock" aria-live="off">{!connected ? "Reconnecting…" :
            remaining === null ? "Q&A open" : remaining ? <>Q&amp;A open <b>{remaining}s</b></> : "Q&A closed"}</span>
          <button ref={back} className="control" onClick={() => dialog.current?.close()}>Back to table</button>
        </div>
        {selected ? <>
          <article aria-live="polite"><CardText group={selected} /></article>
          {many && <div className="paging">
            <button className="control" disabled={!current} onClick={() => show(groups[current - 1].text)}>Newer</button>
            <span>{current + 1} of {groups.length}</span>
            <button className="control" disabled={current === groups.length - 1}
              onClick={() => show(groups[current + 1].text)}>Older</button>
          </div>}
        </> : <>
          {groups.length > 7 && <input type="search" aria-label="Search questions and names"
            placeholder="Search questions and names" value={search} onChange={e => setSearch(e.target.value)} />}
          {!matches.length && <p role="status">No matching questions.</p>}
          {!!matches.length && <QuestionList key={query} matches={matches} origin={origin.current} read={show} />}
        </>}
      </div>}
    </dialog>
  </div>;
});
