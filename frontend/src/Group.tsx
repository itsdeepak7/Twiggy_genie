import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, GroupState, Options } from "./api";
import { FoodFields } from "./ProfileForm";

export function GroupPage({ code }: { code: string }) {
  const key = `twiggy_group_${code}`;
  const [secret, setSecret] = useState(localStorage.getItem(key));
  const [state, setState] = useState<GroupState | null>(null);
  const [options, setOptions] = useState<Options | null>(null);
  const [error, setError] = useState("");
  const [ended, setEnded] = useState(false);
  const [form, setForm] = useState({ name: "", diet: "veg", allergens: [] as string[] });
  const headers: Record<string, string> = secret ? { "X-Member": secret } : {};

  const refresh = useCallback(async () => {
    try { setState(await api<GroupState>(`/group/${code}`, "GET", undefined, secret ? { "X-Member": secret } : {})); }
    catch (e) {
      if ((e as any).status === 403) { localStorage.removeItem(key); setSecret(null); }
      else if ((e as any).status === 404) setEnded(true);
      else setError((e as Error).message);
    }
  }, [code, secret, key]);

  useEffect(() => { api<Options>("/options").then(setOptions).catch((e) => setError(e.message)); }, []);
  useEffect(() => {
    refresh();
    if (ended) return;
    const t = setInterval(() => { if (!document.hidden) refresh(); }, 5000);
    return () => clearInterval(t);
  }, [refresh, ended]);

  async function join(e: FormEvent) {
    e.preventDefault(); setError("");
    try {
      const r = await api<{ secret: string }>(`/group/${code}/join`, "POST", form);
      localStorage.setItem(key, r.secret); setSecret(r.secret);
    } catch (err) { setError((err as Error).message); }
  }
  async function change(path: string, method: string, body: object) {
    setError("");
    try { setState(await api<GroupState>(`/group/${code}${path}`, method, body, headers)); } catch (e) { setError((e as Error).message); }
  }

  if (ended) return <main className="welcome"><h1>This group order has ended</h1><p>The host has placed the order, or the link is wrong.</p></main>;
  if (!state || !options) return <p className="center">{error || "Loading…"}</p>;
  if (!state.member) return (
    <main className="welcome">
      <h1>Join {state.host}'s order</h1>
      <p>{state.restaurant_name ? `Ordering from ${state.restaurant_name}.` : "They haven't picked a restaurant yet."} You'll only be able to add dishes that suit you.</p>
      <form className="form" onSubmit={join}>
        <label>Your name <input required maxLength={40} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
        <FoodFields diet={form.diet} allergens={form.allergens} options={options.allergens} onChange={(v) => setForm({ ...form, ...v })} />
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary">Join</button>
      </form>
    </main>
  );
  const mine = (id: string) => state.items.find((i) => i.mine && i.dish_id === id)?.quantity ?? 0;
  return (
    <main className="group">
      <h1>{state.host}'s order{state.restaurant_name ? ` from ${state.restaurant_name}` : ""}</h1>
      <p className="muted">{state.member.name}: {state.member.diet}{state.member.allergens.length ? `, no ${state.member.allergens.join(", ").replaceAll("_", " ")}` : ""}. {state.host} will place the order.</p>
      {error && <p className="error" role="alert">{error}</p>}
      <section>
        <h2>So far: ₹{state.total}</h2>
        <ul>{state.items.map((i, n) => <li key={n}>{i.quantity} × {i.name}, {i.mine ? "you" : i.for_person}</li>)}</ul>
      </section>
      <h2>Menu</h2>
      {!state.menu.length && <p>Waiting for {state.host} to pick a restaurant.</p>}
      <ul className="menu">
        {[...state.menu].sort((a, b) => Number(b.can_order) - Number(a.can_order)).map((d) => (
          <li key={d.dish_id} className={d.can_order ? "" : "blocked"}>
            <span><i className={`dot ${d.veg_type}`} title={d.veg_type} /> {d.name}<small className="muted">{d.can_order ? `spice ${d.spice_level}/5` : d.blocked_reasons.join("; ")}</small></span>
            <span>₹{d.price}</span>
            {mine(d.dish_id) > 0 && <button onClick={() => change(`/items/${d.dish_id}`, "PUT", { quantity: mine(d.dish_id) - 1 })}>Remove one</button>}
            <button disabled={!d.can_order} onClick={() => change("/items", "POST", { dish_id: d.dish_id })}>Add</button>
          </li>
        ))}
      </ul>
    </main>
  );
}
