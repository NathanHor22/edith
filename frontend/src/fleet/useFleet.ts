import { useCallback, useEffect, useRef, useState } from "react";

export const links = { online: "Online", resting: "Resting", overdue: "Overdue", unseen: "No report" };
export const voices = {
  online: "Ready", sleeping: "Sleeping", offline: "Offline", waiting: "Waiting",
  unprovisioned: "Not set up", expired: "Expired", returning: "Returning",
};
export type Reading = {
  control: string; included: boolean; port?: string; name?: string; code: string; voice: keyof typeof voices; link: keyof typeof links;
  firmware: string | null; transport: "usb" | "wifi" | null; age: number | null;
  mv: number | null; charging: boolean | null; storage: boolean | null;
};
export type Frame = {
  reader?: "loading" | "ready" | "failed";
  wired: boolean; available: { port: string; control: string }[];
  sessions: { id: string | null; room: string; open: boolean }[];
  name: string; status: string; monitor: boolean; open_rooms: number; badges: Reading[];
};
type Session = { event: string; token: string };
type Status = { frame: Frame; time: string } | "offline" | "connecting";

export function useFleet() {
  const [session, connect] = useState<Session>();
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
    const url = "/venue/v1/events/" + encodeURIComponent(session.event) + "/fleet";
    const headers = { Authorization: "Bearer " + session.token };
    let connected = false;
    let disposed = false;
    let request: AbortController | undefined;
    let timer: number | undefined;
    async function refresh() {
      if (disposed || request) return;
      clearTimeout(timer);
      const controller = request = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 5000);
      try {
        const res = await fetch(url, { signal: controller.signal, cache: "no-store", redirect: "error", headers });
        if (disposed || controller !== request) return;
        if ([401, 403, 422].includes(res.status)) return leave("Check the event ID and operator token.");
        if (!res.ok) throw Error();
        const frame: Frame = await res.json();
        if (disposed || controller !== request) return;
        connected = true;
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
          if (!disposed) timer = window.setTimeout(refresh, 3000);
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
  }, [session, leave]);
  return { status, error, leave, connect, session, refresh: () => refreshNow.current(), busy: !!session && status === "connecting" };
}
