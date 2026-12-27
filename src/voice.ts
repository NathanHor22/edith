// Historical Quipus adapter. Voice access is separate from contact access.
export interface Env {
  WATCH_SECRET: string;
  OPENAI_API_KEY: string;
  CLAUDE_ROUTINE_ID: string;
  CLAUDE_ROUTINE_TOKEN: string;
}

const MAX_AUDIO_BYTES = 25_000_000; // OpenAI's limit for one file
const MAX_CHAT_CHARACTERS = 65_000; // Claude accepts 65,536 for one chat

const reply = (body: object, status = 200) => Response.json(body, { status });

const digest = async (text: string) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));

async function isWatch(request: Request, env: Env) {
  const [given, expected] = await Promise.all([digest(request.headers.get("authorization") ?? ""), digest(`Bearer ${env.WATCH_SECRET}`)]);

  return Boolean(env.WATCH_SECRET) && given.every((byte, index) => byte === expected[index]);
}

async function transcribe(request: Request, env: Env) {
  if (Number(request.headers.get("content-length")) > MAX_AUDIO_BYTES) return reply({ error: "Audio piece is too large." }, 413);
  const form = new FormData();
  form.append("model", "gpt-transcribe");
  form.append("file", new File([await request.arrayBuffer()], "piece.wav", { type: "audio/wav" }));
  form.append("prompt", "A business conversation in Malaysia. Speakers switch between languages mid-sentence.");
  for (const language of ["en", "ms", "zh", "ta"]) form.append("languages[]", language);

  if (!env.OPENAI_API_KEY) return reply({ error: "Transcription disabled." }, 503);
  const response = await fetch("https://api.openai.com/v1/audio/transcriptions", {
    method: "POST", headers: { authorization: `Bearer ${env.OPENAI_API_KEY}` }, body: form,
  });

  if (!response.ok) {
    console.error("Transcription failed", response.status);
    return reply({ error: "Transcription failed." }, 502);
  }

  return new Response(((await response.json()) as { text: string }).text);
}

/** Splits at line ends, so a very long conversation becomes several chats instead of losing its end. */
export function split(transcript: string, limit = MAX_CHAT_CHARACTERS) {
  const parts: string[] = [];

  for (let rest = transcript.trim(); rest;) {
    const cut = rest.length <= limit ? rest.length : rest.lastIndexOf("\n", limit);
    const end = cut > 0 ? cut : limit;
    parts.push(rest.slice(0, end));
    rest = rest.slice(end).trim();
  }

  return parts;
}

async function openChat(request: Request, env: Env) {
  if (!env.CLAUDE_ROUTINE_TOKEN || !env.CLAUDE_ROUTINE_ID) return reply({ error: "Chat disabled." }, 503);
  const parts = split(await request.text());
  if (!parts.length) return reply({ error: "The transcript is empty." }, 400);
  let url = "";

  // shortcut: if part 2 of an 80+ minute talk fails, the watch's retry opens part 1 again; add a memory of sent parts if it bites.
  for (const [index, part] of parts.entries()) {
    const text = parts.length > 1 ? `Part ${index + 1} of ${parts.length}\n\n${part}` : part;
    const response = await fetch(`https://api.anthropic.com/v1/claude_code/routines/${env.CLAUDE_ROUTINE_ID}/fire`, {
      method: "POST",
      headers: { authorization: `Bearer ${env.CLAUDE_ROUTINE_TOKEN}`, "anthropic-version": "2026-10-21", "content-type": "application/json" },
      body: JSON.stringify({ text }),
    });

    if (!response.ok) {
      console.error("Chat creation failed", response.status);
      return reply({ error: "The chat could not be opened." }, 502);
    }

    url ||= ((await response.json()) as { claude_code_session_url: string }).claude_code_session_url;
  }

  return new Response(url);
}

export default {
  async fetch(request: Request, env: Env) {
    if (!(await isWatch(request, env))) return reply({ error: "Unknown watch." }, 401);
    const route = `${request.method} ${new URL(request.url).pathname}`;
    if (route === "POST /transcribe") return transcribe(request, env);
    if (route === "POST /chat") return openChat(request, env);
    return reply({ error: "Not found." }, 404);
  },
} satisfies ExportedHandler<Env>;
