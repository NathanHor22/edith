import { useState } from "react";

const phases = [
  { name: "Session", hours: 8 }, { name: "Networking", hours: 3 },
  { name: "Name card", hours: 0.5 }, { name: "Voice Q&A", hours: 0.5 },
];
const boards = ["Waveshare", "LCDWiki"];
const hours = phases.reduce((total, phase) => total + phase.hours, 0);
const format = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 1 });

export function Battery() {
  const [capacity, setCapacity] = useState("1000");
  const [values, setValues] = useState<Record<string, string>>({});
  const cap = Number(capacity);
  const valid = Number.isFinite(cap) && cap >= 1;
  const limit = cap * 0.8;
  const totals = boards.map((_, b) => {
    const currents = phases.map((_, i) => Number(values["v" + b + i]));
    const total = phases.reduce((sum, phase, i) => sum + currents[i] * phase.hours, 0);
    return valid && currents.every(v => v >= 0.001) && Number.isFinite(total) ? total : null;
  });
  const [a, b] = totals;
  let note = "Enter all four average currents for each board. No currents are assumed.";
  if (!valid) note = "Enter a usable battery capacity of at least 1 mAh.";
  else if (a !== null && b !== null) {
    const diff = a - b;
    note = (Math.abs(diff) < 0.05 ? "Projected use is equal." :
      boards[diff < 0 ? 0 : 1] + " uses " + format(Math.abs(diff)) + " mAh less per day.") +
      " Verify with a 12-hour discharge trial.";
  } else if (a !== null || b !== null) note = "Complete both columns to compare the boards.";
  return <main>
    <header><b className="brand"><i aria-hidden="true" />EDITH</b>Battery calculator</header>
    <h1>{hours}-hour battery trial</h1>
    <p>Compare two badges over the same day with 20% charge in reserve.</p>
    <div className="summary">
      <label>Capacity (mAh)<input id="capacity" type="number" min="1" step="any" value={capacity}
        onChange={e => setCapacity(e.target.value)} /></label>
      <div className="metric">Daily budget<strong id="budget">{valid ? format(limit) + " mAh" : "—"}</strong></div>
      <div className="metric">Average limit<strong id="limit">{valid ? format(limit / hours) + " mA" : "—"}</strong></div>
    </div>
    <p>Enter average current in mA for each activity, including sleep and transmission bursts.</p>
    <div className="entry heading"><span>Activity<small>Time per day</small></span>
      <span>Waveshare<small>1.54″ · button</small></span><span>LCDWiki<small>2.8″ · touch</small></span></div>
    <div id="rows">{phases.map(({ name, hours }, i) => <div key={name} className="entry">
      <span>{name}<small>{hours < 1 ? hours * 60 + " min" : hours + " h"}</small></span>
      {boards.map((board, b) => {
        const key = "v" + b + i;
        return <input key={key} id={key} type="number" min="0.001" step="any" inputMode="decimal" placeholder="mA"
          aria-label={board + " " + name + " mean battery current in mA"} value={values[key] ?? ""}
          onChange={e => setValues({ ...values, [key]: e.target.value })} />;
      })}
    </div>)}</div>
    <div id="plot" aria-live="polite">{totals.map((total, i) => <div key={i} className="result">
      <span>{boards[i]}</span>
      <div className="bar"><progress aria-label={boards[i] + " projected charge used"} max={valid ? cap : 1}
        value={total === null ? 0 : Math.min(cap, total)} /></div>
      <output id={"result" + i}>{total === null ? "Awaiting data" :
        format(total) + " mAh · " + (total <= limit ? "Pass" : "Over")}</output>
    </div>)}</div>
    <p>The marker shows 80% of a full charge. A pass is a projection based on your readings.</p>
    <div className="tail"><p id="note" aria-live="polite">{note}</p>
      <button type="button" id="clear" onClick={() => setValues({})}>Clear readings</button></div>
  </main>;
}
