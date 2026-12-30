import { useEffect, useState } from "react";

export type Role = "moderator" | "speaker" | "stage" | "board";
export type Connection = { id: string; token: string; view: Role; base?: string;
  stream?: (id: string, token: string, signal: AbortSignal) => Promise<Response> };
export type Draft = { device: string; id: string; text: string; alternative?: string };
export type Group = { text: string; count: number; names?: string[] };
export type Reading = { text: string; approved: boolean; preview?: boolean };
export type Match = { group: string; representative: string };
export type Frame = {
  room: string;
  deadline: number;
  finish: number;
  now: number;
  published: number;
  received?: number;
  pending?: number;
  transcribing?: number;
  capture?: { invited: number; recording: number; sending: number; retry: number };
  unavailable?: number;
  feed?: Reading[];
  groups?: Group[];
  queue?: Draft[];
};
type Message = ({ type: "snapshot" } & Frame) |
  ({ type: "update"; prepend?: Group[]; previous?: number } & Partial<Frame>) | { type: "closed" };
type State = { frame?: Frame; synced: number; status: "Connecting" | "Live" | "Reconnecting" };

export function request(token: string, signal: AbortSignal, body?: object): RequestInit {
  const headers = new Headers({ Authorization: "Bearer " + token });
  if (!body) return { headers, signal };
  headers.set("Content-Type", "application/json");
  return { method: "POST", body: JSON.stringify(body), headers, signal };
}

const connecting: State = { synced: 0, status: "Connecting" };

// Only a new prefix against a known revision can extend a field. A fresh connection starts with a
// snapshot. Never append a re-sent row or carry a draft into another view.
export function useStream(session: Connection | undefined, onClosed: (reason: string) => void): State {
  const [state, setState] = useState<State & { source?: Connection }>(connecting);
  useEffect(() => {
    if (!session) return;
    const source = session;
    let disposed = false;
    let retry: number | undefined;
    let delay = 400;
    let attempt: AbortController;
    async function connect() {
      attempt = new AbortController();
      const timeout = () => attempt.abort();
      let watchdog = window.setTimeout(timeout, 12000);
      try {
        const url = (source.base ?? "") + "v1/sessions/" + source.id + "/live?view=" + source.view;
        const response = await (source.stream
          ? source.stream(source.id, source.token, attempt.signal)
          : fetch(url, request(source.token, attempt.signal)));
        if (disposed) return;
        if ([401, 403, 404, 422].includes(response.status)) {
          onClosed("Check the view, session ID and access token.");
          return;
        }
        if (!response.ok || !response.body) throw Error();
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let partial = "";
        let frame: Frame | undefined;
        while (!disposed) {
          const { value, done } = await reader.read();
          if (done) break;
          if (disposed) return;
          const lines = (partial + value).split("\n");
          partial = lines.pop()!;
          for (const line of lines) {
            const msg: Message = JSON.parse(line);
            if (msg.type === "closed") {
              onClosed("Access ended. Sign in again.");
              return;
            }
            if (msg.type === "snapshot") frame = msg;
            else if (frame) {
              const { prepend, previous, ...changes } = msg;
              if (prepend) {
                if (!frame.groups || previous !== frame.published || !changes.published ||
                    changes.published <= previous) throw Error("Stale board update");
                changes.groups = [...prepend, ...frame.groups];
              }
              frame = { ...frame, ...changes };
            }
            else throw Error();
            setState({ source, frame, status: "Live", synced: performance.now() });
            clearTimeout(watchdog);
            watchdog = window.setTimeout(timeout, 12000);
            delay = 400;
          }
        }
      } catch {
        // Network interruption or incomplete frame. Recover from the next snapshot.
      } finally {
        clearTimeout(watchdog);
        attempt.abort();
      }
      if (disposed) return;
      setState(last => {
        const { frame, synced } = last.source === source ? last : connecting;
        return {
          source, synced, status: "Reconnecting",
          frame: frame && { ...frame, feed: frame.feed?.filter(item => !item.preview) },
        };
      });
      retry = window.setTimeout(connect, delay);
      delay = Math.min(5000, delay * 2);
    }
    void connect();
    return () => {
      disposed = true;
      clearTimeout(retry);
      attempt.abort();
    };
  }, [session, onClosed]);
  // Replay keeps the header mounted. Never show a previous room's snapshot.
  return state.source === session ? state : connecting;
}
