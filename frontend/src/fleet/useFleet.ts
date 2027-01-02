import type { Desk, Operator } from "./transport";
import { useCallback, useEffect, useRef, useState } from "react";

export const links = { online: "Online", resting: "Resting", overdue: "Overdue", unseen: "No report" };
export const voices = {
  online: "Ready", reconnecting: "Reconnecting", sleeping: "Sleeping", offline: "Offline", waiting: "Waiting",
  unprovisioned: "Not set up", expired: "Expired", returning: "Returning",
};
export type Reading = {
  control: string; included: boolean; port?: string; name?: string; code: string; voice: keyof typeof voices; link: keyof typeof links;
  firmware: string | null; transport: "usb" | "wifi" | null; age: number | null;
  mv: number | null; charging: boolean | null; storage: boolean | null;
};
export type Frame = {
  stage?: boolean;
  reader?: "loading" | "ready" | "failed";
  wired: boolean; available: { port: string; control: string }[];
  sessions: { id: string | null; room: string; open: boolean }[];
  name: string; status: string; monitor: boolean; open_rooms: number; badges: Reading[];
};

type Status = { frame: Frame; time: string } | "offline" | "connecting";

export function useFleet(desk: Desk, initial?: Operator) {
  const [session, connect] = useState<Operator | undefined>(initial);
  const [status, setStatus] = useState<Status>("connecting");
  const [error, setError] = useState("");
  const refreshNow = useRef<() => void>(() => {});
  const leave = useCallback((message = "") => {
    connect(undefined);
    setStatus("connecting");
    setError(message);
  }, []);

  useEffect(() => {
    if (!session) return;
    const operator = session;
    let connected = false;
    let disposed = false;
    let request: AbortController | undefined;
    let timer: number | undefined;
    async function refresh() {
      if (disposed || request) return;
      clearTimeout(timer);
      const controller = request = new AbortController();
      let interval = 3000;
      const timeout = window.setTimeout(() => controller.abort(), 5000);
      try {
        const res = await desk.fleet(operator, controller.signal);
        if (disposed || controller !== request) return;
        if (res.status === 410) return leave("The temporary trial ended. Reopen EDITH to start again.");
        if ([401, 403, 422].includes(res.status)) return leave("Check the event ID and operator token.");
        if (!res.ok) throw Error();
        const frame: Frame = await res.json();
        if (disposed || controller !== request) return;
        connected = true;
        if (frame.wired && (frame.reader === "loading" ||
          frame.badges.some(b => b.included && b.age === null))) interval = 400;
        setStatus({ frame, time: new Date().toLocaleTimeString([], { hour12: false }) });
      } catch {
        if (disposed || controller !== request) return;
        if (!connected) return leave("Cannot reach the venue. Check the local pilot.");
        // A stale battery reading must never be presented as current.
        setStatus("offline");
      } finally {
        clearTimeout(timeout);
        if (controller === request) {
          request = undefined;
          if (!disposed) timer = window.setTimeout(refresh, interval);
        }
      }
    }
    refreshNow.current = () => {
      request?.abort();
      request = undefined;
      void refresh();
    };
    const hide = () => leave();
    const visible = () => { if (!document.hidden) void refresh(); };
    window.addEventListener("pagehide", hide);
    document.addEventListener("visibilitychange", visible);
    void refresh();
    return () => {
      disposed = true;
      refreshNow.current = () => {};
      request?.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("pagehide", hide);
    };
  }, [session, leave, desk]);
  return { status, error, leave, connect, session, refresh: () => refreshNow.current(), busy: !!session && status === "connecting" };
}
