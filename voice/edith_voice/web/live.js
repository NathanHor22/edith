"use strict";

const $ = id => document.getElementById(id);
const pad = n => String(n).padStart(2, "0");
const draftKey = item => JSON.stringify([item.device, item.id]);
const fields = ["received", "published", "pending", "transcribing"];
const drafts = new Map();
let current;
let opening;
let playback;

function stopAudio() {
  if (!playback) return;
  playback.audio.pause();
  if (playback.source) URL.revokeObjectURL(playback.source);
  playback.button.textContent = "Listen";
  playback = null;
}

async function listen(session, item, element, button) {
  const same = playback?.element === element;
  stopAudio();
  if (same) return;
  message();
  const audio = new Audio();
  const request = playback = {audio, element, button};
  button.textContent = "Stop";
  try {
    const url = "v1/sessions/" + session.id + "/questions/" + encodeURIComponent(item.device) +
                "/" + encodeURIComponent(item.id) + "/audio";
    const response = await fetch(url, requestOptions(session));
    if (!response.ok) throw new Error();
    const blob = await response.blob();
    if (playback !== request) return;
    request.source = URL.createObjectURL(blob);
    audio.src = request.source;
    audio.addEventListener("ended", () => { if (playback === request) stopAudio(); }, {once: true});
    await audio.play();
  } catch {
    if (playback !== request) return;
    stopAudio();
    message("Audio unavailable. Check the original before publishing.");
  }
}

function message(text = "") {
  $("error").textContent = text;
  $("error").hidden = !text;
}

function statusLine(text, state) {
  $("status").textContent = text;
  $("status").dataset.state = state;
}

function setMode() {
  const mode = $("mode").value;
  const open = mode === "open";
  $("existing").hidden = open;
  $("new").hidden = !open;
  $("sid").required = !open;
  $("event").required = $("hall").required = open;
  $("keyLabel").textContent = mode === "stage" ? "Screen token" : "Staff token";
  $("enter").textContent = open ? "Open Q&A" : mode === "stage" ? "Show questions" :
    mode === "speaker" ? "Show private drafts" : "Review questions";
}

function leave() {
  stopAudio();
  if (current) current.abort.abort();
  current = null;
  drafts.clear();
  $("groups").replaceChildren();
  $("queue").replaceChildren();
  $("display").hidden = $("exit").hidden = true;
  $("login").hidden = false;
  $("room").textContent = "Live Q&A";
  $("key").value = "";
  $("enter").disabled = false;
  message();
  statusLine("Venue", "");
}

function tick() {
  if (!current?.frame) return;
  const frame = current.frame;
  const now = frame.now + (performance.now() - current.sync) / 1000;
  const open = now < frame.deadline;
  const remaining = Math.max(0, Math.ceil((open ? frame.deadline : frame.finish) - now));
  $("clock").textContent = pad(Math.floor(remaining / 60)) + ":" + pad(remaining % 60);
  $("phase").textContent = open ? "Q&A open" : remaining ? "Uploading" : "Q&A closed";
  $("prompt").textContent = current.view === "speaker" ? "Waiting for questions." :
    open && !frame.published ? "Ask a question on your badge." :
    "Waiting for the first published question.";
}

function requestOptions(session, body) {
  const parameters = {headers: {Authorization: "Bearer " + session.token}, signal: session.abort.signal};
  if (body) {
    parameters.method = "POST";
    parameters.headers["Content-Type"] = "application/json";
    parameters.body = JSON.stringify(body);
  }
  return parameters;
}

function buildDraft(session, item) {
  const element = $("draft").content.firstElementChild.cloneNode(true);
  const editor = element.querySelector("textarea");
  editor.value = item.text;
  const match = element.querySelector(".match");
  const matchStatus = element.querySelector(".match-status");
  const check = element.querySelector(".check-match");
  const original = item.text.trim();
  let suggestion;
  let revision = 0;
  let reviewing = false;
  const describeMatch = (text = "") => {
    matchStatus.textContent = text;
    matchStatus.hidden = !text;
  };
  const resetMatch = () => {
    revision++;
    suggestion = null;
    match.hidden = true;
    match.querySelector("p").textContent = "";
    check.disabled = reviewing || editor.value.trim() !== original;
    describeMatch(check.disabled && !reviewing ? "Grouping is available for the original reading." : "");
  };
  editor.addEventListener("input", resetMatch);
  check.addEventListener("click", async () => {
    const pending = ++revision;
    check.disabled = true;
    describeMatch("Checking published questions…");
    try {
      const url = "v1/sessions/" + session.id + "/questions/" + encodeURIComponent(item.device) +
                  "/" + encodeURIComponent(item.id) + "/suggestion";
      const result = await fetch(url, requestOptions(session));
      if (!result.ok) throw new Error();
      const data = await result.json();
      if (pending !== revision || current !== session || !element.isConnected) return;
      suggestion = data.suggestion;
      match.hidden = !suggestion;
      match.querySelector("p").textContent = suggestion?.representative ?? "";
      describeMatch(suggestion ? "" : "No similar published question found.");
    } catch {
      if (pending === revision && current === session) describeMatch("Could not check for similar questions.");
    } finally {
      if (pending === revision) check.disabled = reviewing;
    }
  });
  if (item.alternative) {
    const alternative = element.querySelector(".alternative");
    alternative.hidden = false;
    const copy = alternative.querySelector("p");
    copy.textContent = item.alternative;
    alternative.querySelector(".swap").addEventListener("click", () => {
      [editor.value, copy.textContent] = [copy.textContent, editor.value];
      resetMatch();
    });
  }
  const button = element.querySelector(".listen");
  button.addEventListener("click", () => listen(session, item, element, button));
  let last;
  element.addEventListener("click", async event => {
    const action = event.target.dataset.decision;
    if (!action || reviewing || session !== current) return;
    const decision = action === "reject" ? "reject" : "approve";
    const grouping = action === "merge" ? suggestion : null;
    if (action === "merge" && (!grouping || editor.value.trim() !== original)) return;
    if (playback?.element === element) stopAudio();
    const text = editor.value.trim();
    if (decision === "approve" && !text) {
      editor.focus();
      message("Enter the question before publishing.");
      return;
    }
    const body = {device: item.device, decision, text: decision === "approve" ? text : null};
    if (grouping) {
      body.group = grouping.group;
      body.representative = grouping.representative;
    } else if (decision === "approve") {
      body.separate = true;
    }
    const request = JSON.stringify(body);
    if (last?.request !== request) last = {request, body: {...body, operation: crypto.randomUUID()}};
    const inputs = element.querySelectorAll("button, textarea");
    reviewing = true;
    inputs.forEach(input => input.disabled = true);
    message();
    try {
      const url = "v1/sessions/" + session.id + "/questions/" + encodeURIComponent(item.id) + "/review";
      const result = await fetch(url, requestOptions(session, last.body));
      if (grouping && result.status === 409) {
        reviewing = false;
        inputs.forEach(input => input.disabled = false);
        resetMatch();
        describeMatch("The group changed. Check for similar questions again.");
        return;
      }
      if (!result.ok) throw new Error();
      // The next committed queue snapshot removes this exact draft.
    } catch {
      if (session !== current) return;
      reviewing = false;
      inputs.forEach(input => input.disabled = false);
      check.disabled = editor.value.trim() !== original;
      message("Decision unconfirmed. Check the connection and try again.");
    }
  });
  return element;
}

function showDrafts(session, queue) {
  const active = new Set(queue.map(draftKey));
  for (const [id, element] of drafts) {
    if (active.has(id)) continue;
    if (playback?.element === element) stopAudio();
    element.remove();
    drafts.delete(id);
  }
  // Reuse existing inputs so an arriving transcript cannot erase an edit.
  queue.forEach((item, index) => {
    const id = draftKey(item);
    if (!drafts.has(id)) drafts.set(id, buildDraft(session, item));
    const entry = drafts.get(id);
    const next = $("queue").children[index];
    if (entry !== next) $("queue").insertBefore(entry, next || null);
  });
  $("waiting").hidden = queue.length > 0;
}

function showQuestions(groups, privateFeed = false) {
  const fragment = document.createDocumentFragment();
  for (const group of groups) {
    const row = document.createElement("div");
    row.className = "question";
    const text = document.createElement("span");
    text.textContent = group.text;
    const count = document.createElement("b");
    count.textContent = privateFeed ? (group.approved ? "Published" : "Draft") : "×" + group.count;
    if (privateFeed && group.preview) {
      row.classList.add("preview");
      count.textContent = "Checking";
    }
    row.append(text, count);
    fragment.append(row);
  }
  $("groups").replaceChildren(fragment);
  $("prompt").hidden = groups.length > 0;
}

function render(session, frame) {
  if (session !== current) return;
  if (frame.type === "snapshot") {
    session.frame = {};
    $("display").classList.toggle("private", session.moderate);
    $("backstage").hidden = $("tools").hidden = $("reviewStats").hidden = !session.moderate;
    $("session").textContent = session.id;
    $("link").href = "live#" + session.id;
    $("room").textContent = frame.room;
    $("heading").textContent = session.view === "speaker" ? "Private · includes unreviewed drafts" : "Audience questions";
    $("inbox").hidden = session.view === "stage";
    $("publicTotal").hidden = session.view !== "stage";
    $("published").hidden = !session.moderate;
    $("display").hidden = false;
  }
  Object.assign(session.frame, frame);
  session.sync = performance.now();
  statusLine("Live", "live");
  if (session.view === "stage") $("approved").textContent = session.frame.published;
  fields.forEach(id => {
    if (id in frame) $(id).textContent = frame[id];
  });
  if ("unavailable" in frame) {
    $("unavailable").textContent = frame.unavailable ? frame.unavailable + " unavailable" : "";
  }
  if (frame.groups) showQuestions(frame.groups);
  if (frame.feed) showQuestions(frame.feed, true);
  if (frame.queue) showDrafts(session, frame.queue);
  tick();
}

async function follow(session) {
  const path = "v1/sessions/" + session.id + "/live?view=" + session.view;
  let delay = 400;
  while (session === current) {
    const attempt = new AbortController();
    const cancel = () => attempt.abort();
    session.abort.signal.addEventListener("abort", cancel);
    let timeout = setTimeout(cancel, 12000);
    try {
      const response = await fetch(path, {...requestOptions(session), signal: attempt.signal});
      if (session !== current) return;
      if ([401, 403, 404, 422].includes(response.status)) {
        leave();
        message("Check the view, session ID and access token.");
        return;
      }
      if (!response.ok) throw new Error();
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let partial = "";
      while (session === current) {
        const {value, done} = await reader.read();
        if (done) break;
        const lines = (partial + value).split("\n");
        partial = lines.pop();
        for (const line of lines) {
          const frame = JSON.parse(line);
          if (session !== current) return;
          if (frame.type === "closed") {
            leave();
            message("Access ended. Sign in again.");
            return;
          }
          render(session, frame);
          clearTimeout(timeout);
          timeout = setTimeout(cancel, 12000);
          delay = 400;
        }
      }
    } catch {
      // Reconnect from a complete snapshot, including a lost final update.
    } finally {
      clearTimeout(timeout);
      session.abort.signal.removeEventListener("abort", cancel);
      cancel();
    }
    if (session !== current) return;
    if (session.view === "speaker") {
      for (const row of $("groups").querySelectorAll(".preview")) row.remove();
    }
    statusLine("Reconnecting", "stale");
    await new Promise(resolve => setTimeout(resolve, delay));
    delay = Math.min(5000, delay * 2);
  }
}

$("login").addEventListener("submit", async event => {
  event.preventDefault();
  if (current) return;
  const view = $("mode").value === "open" ? "moderator" : $("mode").value;
  const session = {token: $("key").value.trim(), id: $("sid").value,
                   view, moderate: view === "moderator", abort: new AbortController()};
  current = session;
  $("key").value = "";
  $("enter").disabled = true;
  $("login").hidden = true;
  $("exit").hidden = false;
  message();
  statusLine("Connecting", "");
  if ($("mode").value === "open") {
    try {
      const eventId = $("event").value;
      const room = $("hall").value;
      const windowSeconds = Number($("duration").value);
      if (opening?.room !== room || opening.eventId !== eventId || opening.windowSeconds !== windowSeconds) {
        opening = {room, eventId, windowSeconds, operation: crypto.randomUUID()};
      }
      const response = await fetch("v1/events/" + eventId + "/sessions", requestOptions(session, {
        room, operation: opening.operation, upload_grace_seconds: 45, window_seconds: windowSeconds
      }));
      if (!response.ok) throw new Error();
      session.id = (await response.json()).id;
      if (session !== current) return;
      opening = null;
      $("sid").value = session.id;
      $("mode").value = "moderator";
      setMode();
    } catch {
      if (session !== current) return;
      leave();
      message("Could not open Q&A. Check your token, connection and active room.");
      return;
    }
  }
  await follow(session);
});

$("exit").addEventListener("click", leave);
$("mode").addEventListener("change", setMode);
if (/^#[a-zA-Z0-9_-]{1,90}$/.test(location.hash)) $("sid").value = location.hash.slice(1);
setMode();
setInterval(tick, 250);
