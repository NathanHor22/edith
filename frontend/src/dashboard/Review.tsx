import { useCallback, useEffect, useRef, useState } from "react";
import { request, type Connection, type Draft, type Match } from "./session";

type Props = {
  session: Connection;
  item: Draft;
  playing: boolean;
  toggleAudio?: () => void;
  stopAudio: () => void;
};

function Editor({ session, item, playing, toggleAudio, stopAudio }: Props) {
  const path = "v1/sessions/" + session.id + "/questions/";
  const source = path + encodeURIComponent(item.device) + "/" + encodeURIComponent(item.id);
  const editor = useRef<HTMLTextAreaElement>(null);
  const [alternative, setAlternative] = useState(item.alternative);
  const [edited, setEdited] = useState(false);
  const [checking, setChecking] = useState(false);
  const [match, setMatch] = useState<Match | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const last = useRef<{ body: string; operation: string } | null>(null);
  const checkingRequest = useRef<AbortController | null>(null);
  const reviewRequest = useRef<AbortController | null>(null);

  useEffect(() => () => {
    checkingRequest.current?.abort();
    reviewRequest.current?.abort();
  }, []);

  useEffect(() => {
    if (!playing) return;
    const controller = new AbortController();
    const audio = new Audio();
    let url: string | undefined;
    function failed() {
      if (!controller.signal.aborted) {
        setNotice("Audio unavailable. Check the original before publishing.");
        stopAudio();
      }
    }
    audio.onended = stopAudio;
    audio.onerror = failed;
    async function listen() {
      const result = await fetch(source + "/audio", request(session.token, controller.signal));
      if (!result.ok) throw Error();
      const blob = await result.blob();
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      audio.src = url;
      await audio.play();
    }
    void listen().catch(failed);
    return () => {
      controller.abort();
      audio.onended = audio.onerror = null;
      audio.pause();
      if (url) URL.revokeObjectURL(url);
    };
  }, [playing, source, session.token, stopAudio]);

  function resetMatch() {
    checkingRequest.current?.abort();
    setChecking(false);
    setMatch(null);
    setNotice("");
    setEdited(editor.current!.value.trim() !== item.text.trim());
  }

  async function check() {
    resetMatch();
    const controller = checkingRequest.current = new AbortController();
    setChecking(true);
    try {
      const result = await fetch(source + "/suggestion", request(session.token, controller.signal));
      if (!result.ok) throw Error();
      const { suggestion }: { suggestion: Match | null } = await result.json();
      if (controller.signal.aborted) return;
      setMatch(suggestion);
      if (!suggestion) setNotice("No similar published question found.");
    } catch {
      if (!controller.signal.aborted) setNotice("Could not check for similar questions.");
    } finally {
      if (!controller.signal.aborted) setChecking(false);
    }
  }

  async function decide(action: "approve" | "reject" | "merge") {
    if (reviewRequest.current) return;
    const text = editor.current!.value.trim();
    const reject = action === "reject";
    if (!reject && !text) {
      editor.current!.focus();
      setNotice("Enter the question before publishing.");
      return;
    }
    if (action === "merge" && (!match || text !== item.text.trim())) return;
    if (playing) stopAudio();
    const body = {
      device: item.device, decision: reject ? "reject" : "approve", text: reject ? null : text,
      ...(action === "merge" ? { group: match!.group, representative: match!.representative }
        : reject ? {} : { separate: true }),
    };
    // Reuse the operation only for a retry of precisely the same decision.
    const signature = JSON.stringify(body);
    if (last.current?.body !== signature) last.current = { body: signature, operation: crypto.randomUUID() };
    checkingRequest.current?.abort();
    setChecking(false);
    setBusy(true);
    setNotice("");
    const controller = reviewRequest.current = new AbortController();
    try {
      const result = await fetch(path + encodeURIComponent(item.id) + "/review",
        request(session.token, controller.signal, { ...body, operation: last.current.operation }));
      if (result.ok) return; // the stream removes the committed row
      if (action !== "merge" || result.status !== 409) throw Error();
      resetMatch();
      setNotice("The group changed. Check for similar questions again.");
    } catch {
      if (controller.signal.aborted) return;
      setNotice("Decision unconfirmed. Check the connection and try again.");
    }
    reviewRequest.current = null;
    setBusy(false);
  }

  return <div className="draft" data-device={item.device} data-question={item.id}>
    <textarea aria-label="Question to publish" ref={editor} rows={3} maxLength={4000}
      defaultValue={item.text} onChange={resetMatch} disabled={busy} />
    {alternative !== undefined && <div className="alternative">
      <span>Second reading</span><p>{alternative}</p>
      <button className="swap plain" disabled={busy} onClick={() => {
        setAlternative(editor.current!.value);
        editor.current!.value = alternative;
        resetMatch();
      }}>Swap drafts</button>
    </div>}
    {match && <div className="match">
      <span>Similar published question</span><p>{match.representative}</p>
      <button data-decision="merge" disabled={busy} onClick={() => decide("merge")}>Publish in this group</button>
    </div>}
    <p className="match-status" role="status">{notice || (edited ? "Grouping is available for the original reading." : "")}</p>
    <div className="actions">
      {toggleAudio && <button className="listen plain" disabled={busy} onClick={toggleAudio}>{playing ? "Stop" : "Listen"}</button>}
      <button className="check-match plain" disabled={busy || checking || edited} onClick={check}>
        {checking ? "Checking…" : "Check for similar questions"}
      </button>
      <button className="plain" data-decision="reject" disabled={busy} onClick={() => decide("reject")}>Dismiss</button>
      <button data-decision="approve" disabled={busy} onClick={() => decide("approve")}>Publish</button>
    </div>
  </div>;
}

export function Review({ session, queue, audio }: { session: Connection; queue: Draft[]; audio: boolean }) {
  const [active, setActive] = useState("");
  const stop = useCallback(() => setActive(""), []);
  return <div id="queue">{queue.map(item => {
    const id = item.device + "/" + item.id;
    return <Editor key={id} session={session} item={item} playing={active === id}
      toggleAudio={audio ? () => setActive(active === id ? "" : id) : undefined}
      stopAudio={stop} />;
  })}</div>;
}
