
import { useEffect, useState } from "react";

type Draft = { meeting:number; position:number; contact:string; words:string; when?:string };
type Action = { id:string; action:string; owner:"me"|"them"|"unknown"; deadline?:string };
type Review = {
  enabled:boolean;
  suggestions:Draft[];
  nearby?:{name:string; last:number}[];
  handbook:{
    people:{ name:string; actions:Action[]; draft:string; next:string }[];
    days?:{day:string; contacts:number; actions:number; promises:number; opportunities:number}[];
  };
};

type Props = {
  request:(body:Record<string, unknown>) => Promise<{ status:number; body:string }>;
  close:() => void;
};

export function Personal({request, close}: Props) {
  const [state, setState] = useState<Review>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [forget, setForget] = useState(false);

  async function act(action:string, fields:Record<string, unknown> = {}) {
    if (busy) return;
    setBusy(true);
    setNotice("");
    setForget(false);
    try {
      const response = await request({action, ...fields});
      if (response.status !== 200) {
        if (response.status === 403 || action === "status") setState(undefined);
        setNotice(response.status === 409 ? "Refresh and check that your badge and local model are ready."
          : "Check your current badge and event.");
        return;
      }
      const data = JSON.parse(response.body);
      if (action === "export") setNotice("Saved in Downloads / " + data.folder);
      else setState(data);
    } catch {
      setState(undefined);
      setNotice("The local service is unavailable.");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void act("status");
    let timer = window.setTimeout(close, 90000);
    function reset() { window.clearTimeout(timer); timer = window.setTimeout(close, 90000); }
    window.addEventListener("keydown", reset);
    window.addEventListener("pointerdown", reset);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("keydown", reset);
      window.removeEventListener("pointerdown", reset);
    };
  }, []);

  return <main className="personal">
    <header>
      <div className="brand"><i aria-hidden="true" />EDITH</div>
      <span className="product">Private review</span>
      <button onClick={close}>Close window</button>
    </header>
    <section>
      <div className="personal-line">
        <h1>Conversation memory</h1>
        <button disabled={busy} onClick={() => act("status")}>Refresh</button>
      </div>
      <div role="status">{notice}</div>
      {state && <>
        <p>When you both choose memory and connect your badges, one microphone listens for up to
          three minutes. Both screens show “Memory on”. Speak away from others. Nearby voices can be picked up.</p>
        {state.enabled ? <>
          <p><strong>On for this event.</strong> Press − to undo in the first 30 seconds or stop after that.</p>
          {forget ? <>
            <p>Turning off deletes saved follow-ups involving you from both accounts on this PC. Exported copies stay intact.</p>
            <button disabled={busy} onClick={() => act("withdraw")}>Turn off and delete</button>
            <button onClick={() => setForget(false)}>Cancel</button>
          </> : <button disabled={busy} onClick={() => setForget(true)}>Turn off…</button>}
        </> : <button className="primary" disabled={busy} onClick={() => act("enable")}>Remember my conversations</button>}
      </>}
    </section>
    {state?.enabled && <section>
      <h2>Check suggestions</h2>
      <p>Check who said each line. Suggestions expire after 30 minutes. Only the ones you confirm are saved.</p>
      {state.suggestions.length === 0 && <p>No suggestions waiting.</p>}
      {state.suggestions.map(d => {
        const id = {meeting:d.meeting, position:d.position};
        return <article key={d.meeting + "-" + d.position}>
          <strong>With {d.contact}</strong>
          <p>{d.words}</p>
          <button disabled={busy} onClick={() => act("confirm", {...id, owner:"me"})}>I said this</button>
          <button disabled={busy} onClick={() => act("confirm", {...id, owner:"them"})}>They said this</button>
          <button disabled={busy} onClick={() => act("confirm", id)}>Save unassigned</button>
          <button disabled={busy} onClick={() => act("dismiss", id)}>Dismiss</button>
        </article>;
      })}
    </section>}
    {!!state?.nearby?.length && <section>
      <h2>Nearby during breaks</h2>
      <p>These badges stayed close. Only confirmed follow-ups appear in your export.</p>
      <p>{state.nearby.map(person => person.name).join(", ")}</p>
    </section>}
    {state && state.handbook.people.length > 0 && <section>
      <h2>My follow-ups</h2>
      {state.handbook.days?.map(day => <p key={day.day}>
        {day.day} &middot; {day.contacts} contacts &middot; {day.promises} promises &middot; {day.opportunities} opportunities
      </p>)}
      {state.handbook.people.map(group => <article key={group.actions[0].id}>
        <strong>{group.name}</strong>
        <p>{group.next}</p>
        {group.actions.map(a => <div key={a.id} className="personal-line">
          <p><strong>{{me:"Me", them:"Them", unknown:"Unassigned"}[a.owner]}</strong> · {a.action}</p>
          <button disabled={busy} onClick={() => act("delete", {item:a.id})}>Delete</button>
        </div>)}
      </article>)}
      <p>Save before returning the badge. Files in Downloads are unencrypted. Use a private PC.</p>
      <button className="primary" disabled={busy} onClick={() => act("export")}>Save CSV and JSON</button>
    </section>}
    <p>This window closes after 90 seconds of inactivity.</p>
  </main>;
}
