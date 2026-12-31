import { request } from "../dashboard/session";

export type Operator = { event: string; token: string };
export type Change = { control: string; included: boolean; name?: string };
export type Desk = {
  stage: (operator: Operator, signal: AbortSignal, body: object) => Promise<Response>;
  fleet: (operator: Operator, signal: AbortSignal) => Promise<Response>;
  change: (operator: Operator, signal: AbortSignal, edit: Change) => Promise<Response>;
  start: (operator: Operator, signal: AbortSignal, room: string, operation: string) => Promise<Response>;
  stream: (id: string, token: string, signal: AbortSignal) => Promise<Response>;
};

export const httpDesk: Desk = {
  stage: ({event, token}, signal, body) => fetch("/venue/v1/events/" + encodeURIComponent(event) + "/stage",
    { ...request(token, signal, body), redirect: "error", cache: "no-store" }),
  fleet: ({event, token}, signal) => fetch("/venue/v1/events/" + encodeURIComponent(event) + "/fleet",
    { ...request(token, signal), cache: "no-store", redirect: "error" }),
  change: ({event, token}, signal, {control, ...edit}) => fetch(
    "/venue/v1/events/" + encodeURIComponent(event) + "/fleet/" + encodeURIComponent(control),
    { ...request(token, signal, edit), method: "PUT", redirect: "error" }),
  start: ({event, token}, signal, room, operation) => fetch(
    "/voice/v1/events/" + encodeURIComponent(event) + "/sessions",
    { ...request(token, signal, { operation, room, window_seconds: 60, upload_grace_seconds: 45, instant: true }),
      redirect: "error" }),
  stream: (id, token, signal) => fetch("/voice/v1/sessions/" + encodeURIComponent(id) + "/live?view=board&compact=true",
    { ...request(token, signal), redirect: "error" }),
};
