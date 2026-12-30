import { memo, useEffect, useState, type ReactNode } from "react";
import { Review } from "./Review";
import { useStream, type Connection, type Frame } from "./session";

export function Header({ room = "Live Q&A", status, leave }: {
  room?: string; status: string; leave?: () => void;
}) {
  const state = status === "Live" ? "live" : status === "Reconnecting" ? "stale" : "";
  return <header>
    <b className="brand"><i aria-hidden="true" />EDITH</b>
    <span id="room">{room}</span>
    <span id="status" role="status" data-state={state}>{status}</span>
    {leave && <button className="plain" id="exit" onClick={leave}>Leave</button>}
  </header>;
}

function TimeLeft({ frame, synced }: { frame: Frame; synced: number }) {
  const [, update] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => update(i => i + 1), 250);
    return () => clearInterval(timer);
  }, []);
  const now = frame.now + (performance.now() - synced) / 1000;
  const open = now < frame.deadline;
  const left = Math.max(0, Math.ceil((open ? frame.deadline : frame.finish) - now));
  const pad = (n: number) => String(n).padStart(2, "0");
  return <div>
    <span id="phase">{open ? "Q&A open" : left ? "Uploading" : "Q&A closed"}</span>
    <strong id="clock">{pad(Math.floor(left / 60))}:{pad(left % 60)}</strong>
  </div>;
}

const Questions = memo(function Questions({ feed, groups }: Pick<Frame, "feed" | "groups">) {
  return <div id="groups">{feed ? feed.map((item, index) =>
    <div key={index} className={item.preview ? "question preview" : "question"}>
      <span>{item.text}</span><b>{item.preview ? "Checking" : item.approved ? "Published" : "Draft"}</b>
    </div>) : groups?.map((group, index) =>
    <div key={index} className="question"><span>{group.text}</span><b>×{group.count}</b></div>)}</div>;
});

export function Dashboard({ session, leave, controls, audio = true }: {
  session: Connection; leave: (message: string) => void; controls?: ReactNode; audio?: boolean;
}) {
  const { frame, status, synced } = useStream(session, leave);
  const moderator = session.view === "moderator";
  const speaker = session.view === "speaker";
  const stage = session.view === "stage";
  return <>
    <Header room={frame?.room} status={status} leave={controls ? undefined : () => leave("")} />
    <main>
      {controls}
      {!frame ? <p role="status" className="empty">Connecting to the room…</p> :
        <article id="display" className={moderator ? "private" : speaker ? "speaker" : "stage"}>
          <section className="meters">
            <div hidden={stage}><span>Questions received</span><strong id="received">{frame.received ?? 0}</strong></div>
            <div hidden={!stage}><span>Questions published</span><strong id="approved">{frame.published}</strong></div>
            {moderator && <div><span>Transcribing</span><strong id="transcribing">{frame.transcribing}</strong></div>}
            <TimeLeft frame={frame} synced={synced} />
          </section>
          {moderator && <div id="tools">
            {!!frame.unavailable && <span id="unavailable" role="status">{frame.unavailable} unavailable</span>}
            <span>Session <code id="session">{session.id}</code></span>
            {!controls && <a id="link" target="_blank" rel="noopener" href={"live?review#" + session.id}>Open projector ↗</a>}
          </div>}
          <div id="columns">
            {moderator && <section id="backstage">
              <h2>Ready to review <span id="pending">{frame.pending}</span></h2>
              {!frame.queue?.length && <p className="empty">New transcripts will appear here.</p>}
              <Review session={session} queue={frame.queue ?? []} audio={audio} />
            </section>}
            <section>
              <h2><span id="heading">{speaker ? "Private · includes unreviewed drafts" : "Audience questions"}</span>
                {moderator && <span id="published">{frame.published}</span>}</h2>
              {!(speaker ? frame.feed : frame.groups)?.length && <p className="empty">
                {speaker ? "Waiting for questions." : frame.now < frame.deadline ?
                  "Ask a question on your badge." : "Waiting for the first published question."}
              </p>}
              <Questions feed={speaker ? frame.feed : undefined} groups={speaker ? undefined : frame.groups} />
            </section>
          </div>
        </article>}
    </main>
  </>;
}
