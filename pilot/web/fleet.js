"use strict";

const $ = id => document.getElementById(id);
const metrics = [...document.querySelectorAll(".metrics button")];
const links = {online:"Online", resting:"Resting", overdue:"Overdue", unseen:"No report"};
const voices = {online:"Ready", sleeping:"Sleeping", offline:"Offline", waiting:"Waiting",
  unprovisioned:"Not set up", expired:"Expired", returning:"Returning"};
const labels = [...document.querySelectorAll("th")].map(th => th.textContent);
const pageSize = 25;
let session;
let frame;
let page = 0;
let filter = "all";

const reporting = badge => badge.link === "online" || badge.link === "resting";
const ready = badge => badge.voice === "online";
const attention = badge => !reporting(badge) || badge.storage === false ||
  ["returning", "expired"].includes(badge.voice) || (frame.open_rooms > 0 && !ready(badge));
const filters = {reporting, ready, attention, all:() => true};

function cell(row, text, tone = "", note = "") {
  const td = row.insertCell();
  td.dataset.label = labels[td.cellIndex];
  td.textContent = text;
  td.className = tone;
  if (note) {
    const detail = document.createElement("small");
    detail.textContent = note;
    td.append(detail);
  }
}

function rowFor(badge) {
  const row = document.createElement("tr");
  const {code, link, firmware, mv, charging, storage, transport, voice, age} = badge;
  cell(row, code);
  cell(row, links[link], "link " + link, transport ? (transport === "usb" ? "USB" : "Wi-Fi") : "");
  cell(row, mv === null ? "—" : (mv / 1000).toFixed(3) + " V", "",
    charging === null ? "" : charging ? "Charging" : "Inactive");
  cell(row, firmware ?? "—");
  cell(row, storage === null ? "—" : storage ? "OK" : "Fault", storage === false ? "fault" : "");
  const alert = ["returning", "expired"].includes(voice) || frame.open_rooms > 0;
  cell(row, voices[voice], ready(badge) ? "healthy" : alert ? "fault" : "quiet");
  cell(row, age === null ? "—" : age < 60 ? age + "s ago" :
    age < 3600 ? Math.floor(age / 60) + "m ago" : Math.floor(age / 3600) + "h ago", "quiet");
  return row;
}

function renderTable() {
  if (!frame) return;
  const query = $("search").value.trim().toUpperCase();
  const link = $("connection").value;
  const version = $("version").value;
  const rows = frame.badges.filter(b => filters[filter](b) && b.code.includes(query) &&
    (!link || b.link === link) && (!version || version === b.firmware));
  if ($("order").value === "battery") rows.sort((a, b) => (a.mv ?? Infinity) - (b.mv ?? Infinity));
  if ($("order").value === "age") rows.sort((a, b) => (b.age ?? Infinity) - (a.age ?? Infinity));
  const last = Math.max(0, Math.ceil(rows.length / pageSize) - 1);
  page = Math.min(page, last);
  $("badges").replaceChildren(...rows.slice(page * pageSize, (page + 1) * pageSize).map(rowFor));
  $("count").textContent = rows.length + " of " + frame.badges.length + " badges";
  $("pager").hidden = !last;
  $("previous").disabled = page === 0;
  $("next").disabled = page === last;
  $("page").textContent = "Page " + (page + 1) + " of " + (last + 1);
  $("empty").hidden = rows.length !== 0;
  $("empty").textContent = frame.badges.length ? "No badges match. Reset the filters to see all badges." :
    "No active assignments. Check in a badge to begin.";
}

function selectFilter(next) {
  filter = next;
  page = 0;
  for (const button of metrics) button.setAttribute("aria-pressed", String(filter === button.dataset.filter));
  renderTable();
}

function reset() {
  $("search").value = $("connection").value = $("version").value = "";
  $("order").value = "assigned";
  selectFilter("all");
}

function display(data) {
  frame = data;
  const badges = data.badges;
  $("view").hidden = $("leave").hidden = false;
  $("entry").hidden = true;
  $("readings").hidden = false;
  $("name").textContent = data.name + (data.status === "finalised" ? " · Finalised" : "");
  $("rooms").textContent = data.open_rooms ? data.open_rooms + " Q&A room" +
    (data.open_rooms === 1 ? "" : "s") + " open" : "Q&A closed";
  $("sync").textContent = "Updated " + new Date().toLocaleTimeString([], {hour12:false});
  $("assigned").textContent = badges.length;
  for (const id of ["reporting", "ready", "attention"]) $(id).textContent = badges.filter(filters[id]).length;
  $("attention").toggleAttribute("data-empty", $("attention").textContent === "0");
  const missing = badges.length && !badges.some(reporting);
  $("signal").textContent = !data.monitor || missing ? "No feed" : "Live";
  $("signal").dataset.state = !data.monitor || missing ? "stale" : "live";
  $("notice").hidden = data.monitor && !missing;
  $("notice").textContent = !data.monitor ? "Badge feed unavailable. Check the Kube32 monitor and dashboard directory." :
    "No current badge reports. Check the bridge, controller and badge connections.";
  $("overview").hidden = badges.length <= pageSize;
  const dots = badges.length <= pageSize ? [] : badges.map(badge => {
    const dot = document.createElement("i");
    dot.className = badge.link;
    dot.title = badge.code + " · " + links[badge.link];
    return dot;
  });
  $("matrix").replaceChildren(...dots);
  const versions = [...new Set(badges.map(b => b.firmware).filter(Boolean))].toSorted();
  const selected = $("version").value;
  if ($("version").dataset.list !== versions.join(",")) {
    $("version").replaceChildren(new Option("All firmware", ""), ...versions.map(v => new Option(v, v)));
    $("version").dataset.list = versions.join(",");
    if (versions.includes(selected)) $("version").value = selected;
  }
  renderTable();
}

function clearReadings() {
  frame = null;
  $("readings").hidden = true;
  $("badges").replaceChildren();
  $("matrix").replaceChildren();
  for (const id of ["assigned", "reporting", "ready", "attention", "count", "rooms", "sync"]) $(id).textContent = "";
}

function leave(message = "") {
  clearTimeout(session?.timer);
  session?.request?.abort();
  session = null;
  clearReadings();
  reset();
  $("version").replaceChildren(new Option("All firmware", ""));
  delete $("version").dataset.list;
  $("name").textContent = "";
  $("signal").textContent = "Local desk";
  $("signal").dataset.state = "";
  $("view").hidden = $("leave").hidden = true;
  $("entry").hidden = $("enter").disabled = false;
  $("login").reset();
  $("error").textContent = message;
  $("error").hidden = !message;
}

async function refresh(current) {
  if (session !== current || current.request) return;
  clearTimeout(current.timer);
  const request = current.request = new AbortController();
  const timer = setTimeout(() => request.abort(), 5000);
  try {
    const response = await fetch(current.url, {signal:request.signal, cache:"no-store",
      redirect:"error", headers:{Authorization:"Bearer " + current.key}});
    if (session !== current) return;
    if ([401, 403, 422].includes(response.status)) return leave("Check the event ID and operator token.");
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (session !== current) return;
    display(data);
  } catch {
    if (session !== current) return;
    if (!$("entry").hidden) return leave("Cannot reach the venue. Check the local pilot.");
    clearReadings();
    $("signal").textContent = "Offline";
    $("signal").dataset.state = "stale";
    $("notice").hidden = false;
    $("notice").textContent = "Venue connection lost. Retrying automatically…";
  } finally {
    clearTimeout(timer);
    current.request = null;
    if (session === current) current.timer = setTimeout(() => refresh(current), 3000);
  }
}

$("login").addEventListener("submit", event => {
  event.preventDefault();
  if (session) return;
  $("enter").disabled = $("error").hidden = true;
  session = {url:"/venue/v1/events/" + encodeURIComponent($("event").value) + "/fleet",
    key:$("token").value.trim()};
  $("token").value = "";
  refresh(session);
});
$("leave").addEventListener("click", () => leave());
$("reset").addEventListener("click", reset);
for (const button of metrics) button.addEventListener("click", () => selectFilter(button.dataset.filter));
for (const id of ["search", "connection", "version", "order"]) {
  $(id).addEventListener("input", () => selectFilter(filter));
}
$("previous").addEventListener("click", () => { page--; renderTable(); });
$("next").addEventListener("click", () => { page++; renderTable(); });
window.addEventListener("pagehide", () => leave());
document.addEventListener("visibilitychange", () => {
  if (session && !document.hidden) refresh(session);
});
