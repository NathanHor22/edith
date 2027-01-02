import { createRoot } from "react-dom/client";
import { Channel, invoke } from "@tauri-apps/api/core";
import { Personal } from "./fleet/Personal";
import { Welcome } from "./fleet/Welcome";
import { Fleet } from "./fleet/Fleet";
import type { Desk } from "./fleet/transport";

type Reply = { status: number; body: string };
type Packet = { line: string } | { end: true };

async function call(command: string, signal: AbortSignal, args: Record<string, unknown> = {}) {
  signal.throwIfAborted();
  const { status, body } = await invoke<Reply>(command, args);
  signal.throwIfAborted();
  return new Response(body, { status });
}

const desk: Desk = {
  stage: (_, signal, body) => call("stage", signal, { body }),
  fleet: (_, signal) => call("fleet", signal),
  start: (_, signal, room, operation) => call("start", signal, { room, operation }),
  change: (_, signal, edit) => call("change", signal, { edit }),
  async stream(id, _token, signal) {
    signal.throwIfAborted();
    const key = crypto.randomUUID();
    const channel = new Channel<Packet>();
    const encoder = new TextEncoder();
    let closed = false;
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        const close = () => {
          if (closed) return;
          closed = true;
          controller.close();
        };
        channel.onmessage = packet => {
          if (closed) return;
          if ("line" in packet) controller.enqueue(encoder.encode(packet.line + "\n"));
          else close();
        };
        signal.addEventListener("abort", () => {
          close();
          void invoke("unsubscribe", { key });
        }, { once: true });
      },
    });
    const status = await invoke<number>("subscribe", { id, key, channel });
    if (signal.aborted) {
      void invoke("unsubscribe", { key });
      signal.throwIfAborted();
    }
    return new Response(stream, { status });
  },
};

const root = createRoot(document.getElementById("root")!);
const status = (message: string) => root.render(<div className="launching" role="status">{message}</div>);
status("Opening EDITH…");
invoke<boolean | null>("connect").then((personal) => {
  if (personal === null) {
    root.render(<Welcome desk={desk} open={launch => invoke<void>("open_desk", { launch })}
      close={() => invoke<boolean>("leave_desk")} />);
    return;
  }
  if (personal) {
    root.render(<Personal request={body => invoke<Reply>("memory", {body})} close={() => void invoke("finish_private")} />);
    return;
  }
  // Session credentials never leave the Rust process through the UI bridge.
  root.render(<Fleet desk={desk} initial={{ event: "desktop", token: "" }} />);
}).catch(error => status(typeof error === "string" ? error : "Could not start EDITH."));
