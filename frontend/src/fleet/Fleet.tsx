import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Board } from "../dashboard/Board";
import { request, type Connection } from "../dashboard/session";
import { Badge } from "./Badge";
import { links, useFleet, voices, type Frame, type Reading } from "./useFleet";

const size = 25;
const labels = ["Badge", "Connection", "Battery", "Firmware", "Storage", "Q&A link", "Last report", "Participation"];
const metrics = { all: "Assigned", reporting: "Reporting", ready: "Q&A ready", attention: "Needs attention" };
type Filter = keyof typeof metrics;
const reporting = (b: Reading) => b.link === "online" || b.link === "resting";
const ready = (b: Reading) => b.included && b.voice === "online";
const alert = (b: Reading, rooms: number) => b.voice === "returning" || b.voice === "expired" || (rooms > 0 && b.included && !ready(b));

type Participation = Pick<Reading, "control" | "included">;

type Controls = {
  pending: boolean;
  toggle: (badge: Participation) => void;
};

function Row({ badge, rooms, pending, toggle }: Controls & { badge: Reading; rooms: number }) {
  const { code, link, firmware, mv, charging, storage, transport, voice, age } = badge;
  const elapsed = age === null ? "—" : age < 60 ? age + "s ago" :
    age < 3600 ? Math.floor(age / 60) + "m ago" : Math.floor(age / 3600) + "h ago";
  return <tr>
    <td data-label={labels[0]}>{badge.port ?? code}</td>
    <td data-label={labels[1]} className={"link " + link}>{links[link]}
      {transport && <small>{transport === "usb" ? "USB" : "Wi-Fi"}</small>}</td>
    <td data-label={labels[2]}>{mv === null ? "—" : (mv / 1000).toFixed(3) + " V"}
      {charging !== null && <small>{charging ? "Charging" : "Inactive"}</small>}</td>
    <td data-label={labels[3]}>{firmware ?? "—"}</td>
    <td data-label={labels[4]} className={storage === false ? "fault" : ""}>
      {storage === null ? "—" : storage ? "OK" : "Fault"}</td>
    <td data-label={labels[5]} className={ready(badge) ? "healthy" : alert(badge, rooms) ? "fault" : "quiet"}>
      {badge.included ? voices[voice] : "Removed"}</td>
    <td data-label={labels[6]} className="quiet">{elapsed}</td>
    <td data-label={labels[7]}><button className="participation" disabled={pending || voice === "expired" || voice === "returning"}
      onClick={() => toggle(badge)} aria-label={(badge.included ? "Remove " : "Add back ") + (badge.port ?? code)}>
      {badge.included ? "Remove" : "Add back"}
    </button></td>
  </tr>;
}

const defaults = { search: "", link: "", version: "", order: "assigned", filter: "all" as Filter, page: 0 };

function Readings({ frame, time, pending, toggle, room, setRoom, start, show, message }: Controls & {
  frame: Frame; time: string; room: string; message: string;
  setRoom: (room: string) => void; start: () => void; show: (id: string) => void;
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
    all: () => true, reporting, ready,
    attention: (b: Reading) => !reporting(b) || b.storage === false || alert(b, rooms),
  };
  const query = search.trim().toUpperCase();
  const rows = badges.filter(b => filters[filter](b) && (b.port ?? b.code).toUpperCase().includes(query) &&
    (!link || link === b.link) && (!version || version === b.firmware));
  if (order === "battery") rows.sort((a, b) => (a.mv ?? Infinity) - (b.mv ?? Infinity));
  if (order === "age") rows.sort((a, b) => (b.age ?? -1) - (a.age ?? -1));
  const last = Math.max(0, Math.ceil(rows.length / size) - 1);
  const page = Math.min(last, options.page);
  return <section id="view" className={frame.wired ? "wired" : ""}>
    <div className="heading">
      <div><p className="eyebrow" id="name">{frame.name}{frame.status === "finalised" && " · Finalised"}</p>
        <h1>Badge fleet</h1></div>
      <form className="launch" onSubmit={event => {
        event.preventDefault();
        if (!pending && !current && recipients && frame.status !== "finalised") start();
      }}>
        {!frame.wired && <label>Room <input aria-label="Room" required pattern="[a-zA-Z0-9_\-]{1,90}"
          value={room} onChange={e => setRoom(e.target.value)} disabled={pending} /></label>}
        {current ? <button id="start" type="button" disabled={!current.id || pending}
          onClick={() => current.id && show(current.id)}>{current.id ? "Show Q&A" : "Room busy"}</button> :
          <button id="start" disabled={!recipients || pending || frame.status === "finalised"}>Start Q&amp;A</button>}
      </form>
    </div>
    <div className="session">
      <strong id="rooms">{current ? current.open ? "Q&A open" : "Q&A closed. Finishing uploads…" :
        recipients ? "Ready to invite " + recipients + (recipients === 1 ? " badge" : " badges") + " for 60 seconds." :
        "No badges ready for Q&A."}</strong>
      <span id="sync">Updated {time}</span>
    </div>
    {message && <p role="alert" id="error">{message}</p>}
    {!frame.wired && (!frame.monitor ? <p id="notice" role="alert">Badge feed unavailable. Check the Kube32 monitor and dashboard directory.</p> :
      badges.length > 0 && !badges.some(reporting) && <p id="notice" role="alert">No current badge reports. Check the bridge, controller and badge connections.</p>)}
    <div id="readings">
      <div className="metrics" role="group" aria-label="Filter badges">
        {(Object.keys(metrics) as Filter[]).map(key => {
          const count = badges.filter(filters[key]).length;
          return <button key={key} data-filter={key} aria-pressed={key === filter} onClick={() => select({ filter: key })}>
            {metrics[key]}<strong id={key === "all" ? "assigned" : key} data-empty={count ? undefined : ""}>{count}</strong>
          </button>;
        })}
      </div>
      {badges.length > size && <div id="overview">
        <div id="matrix" aria-hidden="true">{badges.map((b, i) =>
          <i key={i} className={b.link} title={b.code + " · " + links[b.link]} />)}</div>
        <div className="legend">{Object.entries(links).map(([key, label]) =>
          <span key={key} className={key}>{label}</span>)}</div>
      </div>}
      {(!frame.wired || badges.length > size) && <div className="tools">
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
      </div>}
      {frame.available.map(({ port, control }) => <div key={control} className="available">
        <strong>ESP32 · {port}</strong>
        <button className="participation" disabled={pending} aria-label={"Add " + port}
          onClick={() => toggle({ control, included: false })}>Add</button>
      </div>)}
      {badges.length > 0 && <table>
        <thead><tr>{labels.map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody id="badges">{rows.slice(page * size, (page + 1) * size).map(b =>
          <Row key={b.control} badge={b} rooms={rooms} pending={pending} toggle={toggle} />)}</tbody>
      </table>}
      {!rows.length && !frame.available.length && <p id="empty">{badges.length ? "No badges match. Reset the filters to see all badges." :
        frame.wired ? "Connect an EDITH badge by USB." : "No active assignments. Check in a badge to begin."}</p>}
      {last > 0 && <nav id="pager" aria-label="Badge pages">
        <button id="previous" disabled={!page} onClick={() => select({ page: page - 1 })}>← Previous</button>
        <span id="page">Page {page + 1} of {last + 1}</span>
        <button id="next" disabled={page === last} onClick={() => select({ page: page + 1 })}>Next →</button>
      </nav>}
      {frame.wired ? <p className="hint">Attendees press + to speak. Otherwise the microphone stays off.</p> :
      <details><summary>How to read the monitor</summary>
        <p>Remove pauses Q&amp;A for this badge. Add back restores access. Both keep the attendee registered.
          Use the room name configured on the wireless bridge.</p>
        <p>Codes show the first eight characters of an assignment ID. Reporting includes planned Wi-Fi rest.
          Battery and storage clear after 15 seconds without a report, plus planned rest. Firmware shows the last version reported.</p>
        <p>Q&amp;A ready means a recent voice heartbeat. A badge on USB may report health without one.
          Check the microphone separately and open a room before taking questions.</p>
        <p>Attention includes missing reports, storage faults, expired access, returns in progress and unavailable Q&amp;A links while a room is open.</p>
      </details>}
    </div>
  </section>;
}

export function Fleet() {
  const { status, error, connect, leave, busy, session, refresh } = useFleet();
  const [board, setBoard] = useState<Connection>();
  const [room, setRoom] = useState("main");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const operation = useRef<{ room: string; id: string } | undefined>(undefined);
  const action = useRef<AbortController | undefined>(undefined);
  const back = useCallback((reason = "") => {
    setBoard(undefined);
    setMessage(reason);
  }, []);
  useEffect(() => {
    if (!session) {
      setBoard(undefined);
      setMessage("");
      setRoom("main");
      setPending(false);
      operation.current = undefined;
    }
    return () => action.current?.abort();
  }, [session]);

  function show(id: string) {
    if (session) setBoard({ id, token: session.token, view: "board", base: "/voice/" });
  }

  async function change(badge?: Participation) {
    if (!session || pending) return;
    const controller = action.current = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    setPending(true);
    setMessage("");
    const event = encodeURIComponent(session.event);
    try {
      if (badge) {
        const options = request(session.token, controller.signal, { included: !badge.included });
        const result = await fetch("/venue/v1/events/" + event + "/fleet/" + badge.control,
          { ...options, method: "PUT", redirect: "error" });
        if (!result.ok) throw Error();
      } else {
        if (operation.current?.room !== room) operation.current = { room, id: crypto.randomUUID() };
        const result = await fetch("/voice/v1/events/" + event + "/sessions", request(session.token, controller.signal, {
          operation: operation.current.id, room, window_seconds: 60, upload_grace_seconds: 45, instant: true,
        }));
        if (!result.ok) throw Error();
        const opened: { id: string } = await result.json();
        if (controller.signal.aborted) return;
        operation.current = undefined;
        show(opened.id);
      }
    } catch {
      setMessage(badge ? "Could not update this badge. Check its connection." : "Could not start Q&A. Check the room and try again.");
    } finally {
      clearTimeout(timeout);
      setPending(false);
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
  if (session && board) return <Board session={board} leave={back} manage={() => { back(); refresh(); }} />;
  return <>
    <header>
      <b className="brand"><i aria-hidden="true" />EDITH</b><span className="product">Q&amp;A</span>
      <span id="signal" role="status" data-state={stale || status === "offline" ? "stale" : status === "connecting" ? "" : "live"}>
        {status === "connecting" ? busy ? "Connecting" : "Local desk" : status === "offline" ? "Offline" : stale ? "No feed" : "Live"}
      </span>
      {status !== "connecting" && <button type="button" id="leave" onClick={() => leave()}>Sign out</button>}
    </header>
    <main>
      {status === "connecting" ? <section id="entry">
        <form id="login" autoComplete="off" onSubmit={enter}>
          <p className="eyebrow">Operator access</p><h1>Badge fleet</h1>
          <p>Check battery, connectivity and Q&amp;A readiness for your event.</p>
          <label>Event ID<input id="event" name="event" required pattern={"[a-z0-9][a-z0-9\\-]{2,63}"}
            maxLength={64} autoCapitalize="none" spellCheck={false} /></label>
          <label>Operator token<input id="token" name="token" required type="password" maxLength={512} autoComplete="off" /></label>
          <button id="enter" disabled={busy}>Open fleet</button>
          {error && <p id="error" role="alert">{error}</p>}
        </form>
        <Badge />
      </section> : status === "offline" ?
        <p id="notice" role="alert">Venue connection lost. Retrying automatically…</p> :
        <Readings frame={status.frame} time={status.time} room={room} setRoom={setRoom}
          pending={pending} toggle={change} start={() => change()} show={show} message={message} />}
      {typeof status === "object" && !status.frame.wired &&
        <a href="/voice/battery" target="_blank" rel="noopener noreferrer">Battery calculator</a>}
    </main>
  </>;
}
