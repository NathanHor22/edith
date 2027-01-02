import { useEffect, useRef, useState, type FormEvent } from "react";
import { HostBoard } from "./HostBoard";
import { httpDesk, type Desk, type Operator } from "./transport";
import type { Connection } from "../dashboard/session";
import { Badge } from "./Badge";
import { links, useFleet, voices, type Frame, type Reading } from "./useFleet";

const size = 25;
const labels = ["Badge", "Connection", "Battery", "Firmware", "Storage", "Q&A link", "Last report", "Participation"];
const metrics = { all: "Assigned", reporting: "Reporting", ready: "Q&A ready", attention: "Needs attention" };
type Filter = keyof typeof metrics;
const reporting = (b: Reading) => b.link === "online" || b.link === "resting";
const ready = (b: Reading) => b.included && b.voice === "online";
const low = (b: Reading) => b.mv !== null && b.mv <= 3620 && !b.charging;
const reconnecting = (b: Reading) => b.included && b.voice === "reconnecting";
const offline = (b: Reading) => b.included && b.voice === "offline";
const alert = (b: Reading, rooms: number) => reconnecting(b) || b.voice === "returning" || b.voice === "expired" || (rooms > 0 && b.included && !ready(b));

type Participation = Pick<Reading, "control" | "included" | "name">;

type Controls = {
  pending: boolean;
  toggle: (badge: Participation) => void;
};

function ParticipationButton({ badge, pending, toggle }: Controls & { badge: Reading }) {
  const { included, port, code, voice } = badge;
  return <button className="participation" disabled={pending || voice === "expired" || voice === "returning"}
    onClick={() => toggle(badge)} aria-label={(included ? "Remove " : "Add back ") + (port ?? code)}>
    {included ? "Remove" : "Add back"}
  </button>;
}

function Row({ badge, rooms, pending, toggle }: Controls & { badge: Reading; rooms: number }) {
  const { code, link, firmware, mv, charging, storage, transport, voice, age } = badge;
  const elapsed = age === null ? "—" : age < 60 ? age + "s ago" :
    age < 3600 ? Math.floor(age / 60) + "m ago" : Math.floor(age / 3600) + "h ago";
  return <tr>
    <td data-label={labels[0]}>{badge.name ?? badge.port ?? code}{badge.name && <small>{badge.port}</small>}</td>
    <td data-label={labels[1]} className={"link " + link}>{links[link]}
      {transport && <small>{transport === "usb" ? "USB" : "Wi-Fi"}</small>}</td>
    <td data-label={labels[2]} className={low(badge) ? "fault" : ""}>{low(badge) && "Low "}{mv === null ? "—" : (mv / 1000).toFixed(3) + " V"}
      {charging !== null && <small>{charging ? "Charging" : "Inactive"}</small>}</td>
    <td data-label={labels[3]}>{firmware ?? "—"}</td>
    <td data-label={labels[4]} className={storage === false ? "fault" : ""}>
      {storage === null ? "—" : storage ? "OK" : "Fault"}</td>
    <td data-label={labels[5]} className={ready(badge) ? "healthy" : alert(badge, rooms) ? "fault" : "quiet"}>
      {badge.included ? voices[voice] : "Removed"}</td>
    <td data-label={labels[6]} className="quiet">{elapsed}</td>
    <td data-label={labels[7]}><ParticipationButton badge={badge} pending={pending} toggle={toggle} /></td>
  </tr>;
}

function UsbBadges({ frame, pending, toggle, message }: Controls & { frame: Frame; message: string }) {
  const [search, setSearch] = useState("");
  const find = search.trim().toLowerCase();
  const badges = frame.badges.filter(b => (b.name + " " + b.port).toLowerCase().includes(find));
  return <section id="view" className="wired">
    {message && <p role="alert" id="error">{message}</p>}
    {!!frame.available.length && <p>Choose the name to show above each question.</p>}
      {frame.available.map(({ port, control }) => <form key={control} className="available" onSubmit={event => {
        event.preventDefault();
        const name = String(new FormData(event.currentTarget).get("name")).trim();
        toggle({ control, included: false, name });
      }}>
        <strong>{port}</strong>
        <input name="name" maxLength={48} placeholder="Name (optional)" aria-label={"Badge name for " + port} />
        <button className="participation" disabled={pending} aria-label={"Add " + port}>Add</button>
      </form>)}
    {frame.badges.length > size && <input type="search" aria-label="Find a badge" placeholder="Find a name or USB port"
      value={search} onChange={event => setSearch(event.target.value)} />}
    <ul id="badges" aria-label="Assigned badges">
      {badges.map(badge => <li key={badge.control}>
        <div><strong>{badge.name || badge.port}</strong>
          <span>{badge.name && badge.port + " · "}
            <b className={ready(badge) ? "healthy" : ""}>{!badge.included ? "Removed" :
              ready(badge) ? "Ready" : badge.age === null ? "Waiting for badge" : "Disconnected"}</b>
          </span>
        </div>
        <ParticipationButton badge={badge} pending={pending} toggle={toggle} />
      </li>)}
    </ul>
    {find && !badges.length && <p>No badges match this search.</p>}
    {!frame.badges.length && !frame.available.length && <p>Plug an EDITH badge into this computer by USB.</p>}
    {!!frame.badges.length && <p>Remove takes a badge out of Q&amp;A. You can add it back anytime.</p>}
  </section>;
}

const defaults = { search: "", link: "", version: "", order: "assigned", filter: "all" as Filter | "low" | "reconnecting" | "offline", page: 0 };

function Readings({ frame, time, pending, toggle, room, setRoom, message }: Controls & {
  frame: Frame; time: string; room: string; message: string;
  setRoom: (room: string) => void;
}) {
  const { badges, open_rooms: rooms } = frame;
  const [options, setOptions] = useState(defaults);
  const current = frame.sessions.find(s => s.room === room);
  const recipients = badges.filter(ready).length;
  const select = (change: Partial<typeof options>) => setOptions({ ...options, page: 0, ...change });
  const { search, link, order, filter } = options;
  const versions = [...new Set(badges.flatMap(b => b.firmware ? [b.firmware] : []))].sort();
  const version = versions.includes(options.version) ? options.version : "";
  const filters = {
    all: () => true, reporting, ready, low, offline, reconnecting,
    attention: (b: Reading) => !reporting(b) || low(b) || offline(b) || b.storage === false || alert(b, rooms),
  };
  const query = search.trim().toUpperCase();
  const rows = badges.filter(b => filters[filter](b) && [b.code, b.port, b.name].some(value => value?.toUpperCase().includes(query)) &&
    (!link || link === b.link) && (!version || version === b.firmware));
  if (order === "battery") rows.sort((a, b) => (a.mv ?? Infinity) - (b.mv ?? Infinity));
  if (order === "age") rows.sort((a, b) => (b.age ?? -1) - (a.age ?? -1));
  const last = Math.max(0, Math.ceil(rows.length / size) - 1);
  const page = Math.min(last, options.page);
  return <section id="view">
    <div className="heading">
      <div><p className="eyebrow" id="name">{frame.name}{frame.status === "finalised" && " · Finalised"}</p>
        <h2 id="panel-heading">Badge fleet</h2></div>
      {!frame.stage && <label className="launch">Room
        <input aria-label="Room" required maxLength={90} value={room} onChange={e => setRoom(e.target.value)}
          disabled={pending} />
      </label>}
    </div>
    <div className="session">
      <strong id="rooms">{frame.stage ? recipients + (recipients === 1 ? " badge ready" : " badges ready") : current ? current.open ? "Q&A open" : "Q&A closed. Finishing uploads…" :
        recipients ? "Ready to invite " + recipients + (recipients === 1 ? " badge" : " badges") + " for 60 seconds." :
        "No badges ready for Q&A."}</strong>
      <span id="sync">Updated {time}</span>
    </div>
    {message && <p role="alert" id="error">{message}</p>}
    {!frame.monitor ? <p id="notice" role="alert">Health reports are unavailable. Check the local badge service.</p> :
      badges.length > 0 && !badges.some(reporting) && <p id="notice" role="alert">No current badge reports. Check the bridge, controller and badge connections.</p>}
    <div id="readings">
      <div className="metrics" role="group" aria-label="Filter badges">
        {(Object.keys(metrics) as Filter[]).map(key => {
          const count = badges.filter(filters[key]).length;
          return <button key={key} data-filter={key} aria-pressed={key === filter} onClick={() => select({ filter: key })}>
            {metrics[key]}<strong id={key === "all" ? "assigned" : key} data-empty={count ? undefined : ""}>{count}</strong>
          </button>;
        })}
      </div>
      {!!badges.length && <div className="health-filters" role="group" aria-label="Check badge health">
        {(["low", "reconnecting", "offline"] as const).map(key =>
          <button key={key} aria-pressed={filter === key} onClick={() => select({filter: filter === key ? "all" : key})}>
            {badges.filter(filters[key]).length} {{low:"low battery", reconnecting:"reconnecting", offline:"offline"}[key]}
          </button>)}
      </div>}
      {badges.length > size && <div id="overview">
        <div id="matrix" role="group" aria-label="Badge health in check-in order">{badges.map(b => {
          const health = low(b) ? "Low battery" : b.storage === false ? "Storage fault" :
            reconnecting(b) || offline(b) ? voices[b.voice] : links[b.link];
          return <button key={b.control} title={b.code + " / " + health} aria-label={b.code + " / " + health}
            className={low(b) || b.storage === false || reconnecting(b) || offline(b) ? "fault" : b.link}
            onClick={() => setOptions({...defaults, search:b.code})}><i /></button>;
        })}</div>
        <div className="legend">{Object.entries(links).map(([key, label]) =>
          <span key={key} className={key}>{label}</span>)}</div>
      </div>}
      <div className="tools">
        <input id="search" type="search" placeholder="Find badge code" aria-label="Find badge code" autoComplete="off"
          maxLength={32} value={search} onChange={e => select({ search: e.target.value })} />
        <select id="connection" aria-label="Connection" value={link} onChange={e => select({ link: e.target.value })}>
          <option value="">All connections</option>
          {Object.entries(links).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select id="version" aria-label="Firmware" value={version} onChange={e => select({ version: e.target.value })}>
          <option value="">All firmware</option>{versions.map(v => <option key={v}>{v}</option>)}
        </select>
        <select id="order" aria-label="Sort badges" value={order} onChange={e => select({ order: e.target.value })}>
          <option value="assigned">Check-in order</option><option value="battery">Lowest voltage</option>
          <option value="age">Oldest report</option>
        </select>
        <button id="reset" onClick={() => setOptions(defaults)}>Reset</button>
        <span id="count">{rows.length} of {badges.length} badges</span>
      </div>
      {badges.length > 0 && <table>
        <thead><tr>{labels.map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody id="badges">{rows.slice(page * size, (page + 1) * size).map(b =>
          <Row key={b.control} badge={b} rooms={rooms} pending={pending} toggle={toggle} />)}</tbody>
      </table>}
      {!rows.length && <p id="empty">{badges.length ? "No badges match. Reset the filters to see all badges." :
        "No active assignments. Check in a badge to begin."}</p>}
      {last > 0 && <nav id="pager" aria-label="Badge pages">
        <button id="previous" disabled={!page} onClick={() => select({ page: page - 1 })}>← Previous</button>
        <span id="page">Page {page + 1} of {last + 1}</span>
        <button id="next" disabled={page === last} onClick={() => select({ page: page + 1 })}>Next →</button>
      </nav>}
      <details><summary>How to read the monitor</summary>
        <p>Remove pauses Q&amp;A for this badge. Add back restores access. Both keep the attendee registered.
          Use the room name configured on the wireless bridge.</p>
        <p>Codes show the first eight characters of an assignment ID. Reporting includes planned Wi-Fi rest.
          Low battery flags an estimated 15% or less when off charge. Battery and storage clear after 15 seconds without a report, plus planned rest. Firmware shows the last version reported.</p>
        <p>Q&amp;A ready means a connected stage badge or recent voice heartbeat. A badge on USB may report health without one.
          Check the microphone separately and open a room before taking questions.</p>
        <p>Attention includes missing reports, storage faults, expired access, returns in progress and unavailable Q&amp;A links while a room is open.</p>
      </details>
    </div>
  </section>;
}

import { StageBoard } from "./StageBoard";

export function Fleet({ desk = httpDesk, initial, demo, onExit }: {
  desk?: Desk; initial?: Operator; demo?: boolean; onExit?: () => void;
}) {
  const { status, error, connect, leave, busy, session, refresh } = useFleet(desk, initial);
  const [board, setBoard] = useState<Connection>();
  const panel = useRef<HTMLDialogElement>(null);
  const [room, setRoom] = useState("main");
  const [task, setTask] = useState<"badge" | "start">();
  const pending = !!task;
  const [message, setMessage] = useState("");
  const operation = useRef<{ room: string; id: string } | undefined>(undefined);
  const action = useRef<AbortController | undefined>(undefined);
  useEffect(() => {
    if (!session) {
      setBoard(undefined);
      setMessage("");
      setRoom("main");
      setTask(undefined);
      operation.current = undefined;
    }
    return () => action.current?.abort();
  }, [session]);

  const frame = typeof status === "object" ? status.frame : undefined;
  const current = frame?.sessions.find(item => item.room === room);
  // Keep the stream mounted through fleet polls, even after the window closes.
  // A new session in this room also appears on other signed-in host screens.
  useEffect(() => {
    if (!session || !current?.id || current.id === board?.id) return;
    setBoard({ id: current.id, token: session.token, view: "board", stream: desk.stream });
    operation.current = undefined;
    setMessage("");
  }, [session, current?.id, board?.id, desk]);

  async function change(badge?: Participation) {
    if (!session || pending) return;
    const controller = action.current = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    setTask(badge ? "badge" : "start");
    setMessage("");
    try {
      if (badge) {
        const result = await desk.change(session, controller.signal, {
          control: badge.control, included: !badge.included,
          name: badge.control.startsWith("usb-") ? badge.name : undefined,
        });
        if (!result.ok) throw Error();
      } else {
        if (operation.current?.room !== room) operation.current = { room, id: crypto.randomUUID() };
        const result = await desk.start(session, controller.signal, room, operation.current.id);
        if (!result.ok) throw Error();
        const opened: { id: string } = await result.json();
        if (controller.signal.aborted) return;
        operation.current = undefined;
        setBoard({ id: opened.id, token: session.token, view: "board", stream: desk.stream });
      }
    } catch {
      setMessage(badge ? "Could not update this badge. Check its connection." : "Could not start Q&A. Check the room and try again.");
    } finally {
      clearTimeout(timeout);
      setTask(undefined);
      refresh();
    }
  }
  const stale = typeof status === "object" && !status.frame.wired && (!status.frame.monitor ||
    (status.frame.badges.length > 0 && !status.frame.badges.some(reporting)));
  function enter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const token = String(form.get("token")).trim();
    event.currentTarget.querySelector<HTMLInputElement>("#token")!.value = "";
    connect({ event: String(form.get("event")), token });
  }
  const desktop = !!initial || location.hash === "#desktop";
  if (session && status !== "connecting") {
    const readyCount = frame?.badges.filter(ready).length ?? 0;
    const unavailable = !frame ? "Reconnecting…" : frame.status === "finalised" ? "Event ended" :
      !/^[a-zA-Z0-9_-]{1,90}$/.test(room) ? "Choose a room in Badges." :
      !readyCount ? "No badges ready. Open Badges to connect one." : "";
    return <>
      {frame?.stage ? <StageBoard assigned={frame.badges.filter(b => b.included).length} demo={demo} onExit={onExit} desk={desk} operator={session} manage={() => panel.current?.showModal()} /> :
      <HostBoard session={board} leave={leave} start={() => change()} task={task} ready={readyCount}
        wired={!!frame?.wired} reader={frame?.reader} available={frame?.available.length ?? 0} assigned={frame?.badges.length ?? 0}
        manage={() => panel.current?.showModal()} message={message} unavailable={unavailable}
        reserved={current && (current.id ? "active" : "busy")} />}
      <dialog ref={panel} id="fleet-panel" aria-label="Badge fleet">
        <div className="panel-tools">
          {frame?.wired ? <h2 id="panel-heading">Badges</h2> : <span id="signal" role="status" data-state={stale || !frame ? "stale" : "live"}>
            {!frame ? "Offline" : stale ? "No feed" : "Connected"}
          </span>}
          {onExit && !frame?.stage && <button type="button" id="leave" onClick={onExit}>Disconnect</button>}
          {!desktop && <button type="button" id="leave" onClick={() => leave()}>Sign out</button>}
          <button type="button" id="done" onClick={() => panel.current?.close()}>Done</button>
        </div>
        {status === "offline" ? <p id="notice" role="alert">Venue connection lost. Retrying automatically…</p> :
          status.frame.wired ? <UsbBadges frame={status.frame} pending={pending} toggle={change} message={message} /> :
          <Readings frame={status.frame} time={status.time} room={room}
            setRoom={next => { setRoom(next); setBoard(undefined); setMessage(""); }}
            pending={pending} toggle={change} message={message} />}
        {!initial && frame && !frame.wired && <a href="/voice/battery" target="_blank" rel="noopener noreferrer">Battery calculator</a>}
      </dialog>
    </>;
  }
  return <>
    {desktop && <div className="launching" role="status">{error || "Connecting to EDITH…"}
      {error && onExit && <button type="button" onClick={onExit}>Back</button>}</div>}
    <div hidden={desktop}>
    <header>
      <b className="brand"><i aria-hidden="true" />EDITH</b><span className="product">Q&amp;A</span>
    </header>
    <main>
      <section id="entry">
        <form id="login" autoComplete="off" onSubmit={enter}>
          <p className="eyebrow">Operator access</p><h1>Live Q&amp;A</h1>
          <p>Manage badges and open the question board.</p>
          <label>Event ID<input id="event" name="event" required pattern={"[a-z0-9][a-z0-9\\-]{2,63}"}
            maxLength={64} autoCapitalize="none" spellCheck={false} /></label>
          <label>Operator token<input id="token" name="token" required type="password" maxLength={512} autoComplete="off" /></label>
          <button id="enter" disabled={busy}>Open board</button>
          {error && <p id="error" role="alert">{error}</p>}
        </form>
        <Badge />
      </section>
    </main>
    </div>
  </>;
}
