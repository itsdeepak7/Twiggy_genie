import { FormEvent, useState } from "react";
import { Options, Profile } from "./api";

export const DIETS = [["veg", "Vegetarian"], ["jain", "Jain"], ["eggetarian", "Eggetarian"], ["nonveg", "Non-veg"]];

export function FoodFields({ diet, allergens, options, onChange }: {
  diet: string; allergens: string[]; options: string[]; onChange: (v: { diet?: string; allergens?: string[] }) => void;
}) {
  const [other, setOther] = useState("");
  const toggle = (a: string) =>
    onChange({ allergens: allergens.includes(a) ? allergens.filter((x) => x !== a) : [...allergens, a] });
  const addOther = () => {
    const v = other.trim().toLowerCase();
    if (v && !allergens.includes(v)) onChange({ allergens: [...allergens, v] });
    setOther("");
  };
  return (
    <>
      <label>Diet
        <select value={diet} onChange={(e) => onChange({ diet: e.target.value })}>
          {DIETS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </label>
      <fieldset>
        <legend>Allergens to avoid</legend>
        <div className="chips">
          {[...new Set([...options, ...allergens])].map((a) => (
            <button type="button" key={a} aria-pressed={allergens.includes(a)} className="chip" onClick={() => toggle(a)}>
              {a.replace("_", " ")}
            </button>
          ))}
        </div>
        <input aria-label="Another allergen" placeholder="Another allergen, then press Enter" value={other} maxLength={40}
          onChange={(e) => setOther(e.target.value)} onBlur={addOther}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addOther(); } }} />
      </fieldset>
    </>
  );
}

export const EMPTY: Profile = {
  email: null, name: "", diet: "veg", allergens: [], budget: null, city: "Bengaluru", locality: "City Centre", address_line: "",
};

export function ProfileForm({ initial, options, submitLabel, onSubmit, children }: {
  initial: Profile; options: Options; submitLabel: string; onSubmit: (p: Profile) => Promise<void>; children?: React.ReactNode;
}) {
  const [p, setP] = useState(initial);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (v: Partial<Profile>) => setP((old) => ({ ...old, ...v }));
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try { await onSubmit(p); } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="form">
      {children}
      <label>Name <input value={p.name} maxLength={80} onChange={(e) => set({ name: e.target.value })} /></label>
      <FoodFields diet={p.diet} allergens={p.allergens} options={options.allergens} onChange={set} />
      <div className="two">
        <label>City
          <select value={p.city} onChange={(e) => set({ city: e.target.value, locality: options.cities[e.target.value][0] })}>
            {Object.keys(options.cities).map((c) => <option key={c}>{c}</option>)}
          </select>
        </label>
        <label>Area
          <select value={p.locality} onChange={(e) => set({ locality: e.target.value })}>
            {options.cities[p.city].map((l) => <option key={l}>{l}</option>)}
          </select>
        </label>
      </div>
      <label>Flat and street <input value={p.address_line} maxLength={120} onChange={(e) => set({ address_line: e.target.value })} /></label>
      <label>Usual budget per order (₹)
        <input type="number" min={0} value={p.budget ?? ""} placeholder="No limit"
          onChange={(e) => set({ budget: e.target.value ? Number(e.target.value) : null })} />
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? "Saving…" : submitLabel}</button>
    </form>
  );
}
