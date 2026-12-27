import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, Cart, Options, Order, Profile, stream, token } from "./api";
import { Chat } from "./Chat";
import { EMPTY, ProfileForm } from "./ProfileForm";

export function App() {
  const [options, setOptions] = useState<Options | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    (async () => {
      try {
        setOptions(await api<Options>("/options"));
        if (token.get()) setProfile(await api<Profile>("/me"));
      } catch (e) {
        if ((e as any).status === 401) token.set(null);
        else setError("Can't reach Twiggy. The server may be waking up; reload in a minute.");
      } finally { setLoading(false); }
    })();
  }, []);

  if (loading) return <p className="center">Loading…</p>;
  if (error || !options) return <p className="center error" role="alert">{error}</p>;
  if (!profile) return <Welcome options={options} onLogin={(t, p) => { token.set(t); setProfile(p); }} />;
  return <Home profile={profile} options={options} setProfile={setProfile} />;
}

function Welcome({ options, onLogin }: { options: Options; onLogin: (t: string, p: Profile) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("signup");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  type Session = { token: string; profile: Profile };
  async function login(e: FormEvent) {
    e.preventDefault(); setError("");
    try { const s = await api<Session>("/login", "POST", { email, password }); onLogin(s.token, s.profile); }
    catch (err) { setError((err as Error).message); }
  }
  const fields = (
    <>
      <label>Email <input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Password <input type="password" required minLength={mode === "signup" ? 8 : 1}
        autoComplete={mode === "signup" ? "new-password" : "current-password"} value={password}
        onChange={(e) => setPassword(e.target.value)} /></label>
    </>
  );
  return (
    <main className="welcome">
      <h1>Twiggy Genie</h1>
      <p>Tell Genie what you feel like eating. It keeps to your diet and allergens, and never orders without your yes.</p>
      <div className="tabs">
        <button aria-pressed={mode === "signup"} onClick={() => setMode("signup")}>Create account</button>
        <button aria-pressed={mode === "login"} onClick={() => setMode("login")}>Log in</button>
      </div>
      {mode === "login" ? (
        <form className="form" onSubmit={login}>
          {fields}{error && <p className="error" role="alert">{error}</p>}
          <button className="primary">Log in</button>
        </form>
      ) : (
        <ProfileForm initial={EMPTY} options={options} submitLabel="Create account" onSubmit={async (p) => {
          const s = await api<Session>("/signup", "POST", { ...p, email, password });
          onLogin(s.token, s.profile);
        }}>{fields}</ProfileForm>
      )}
    </main>
  );
}

function Home({ profile, options, setProfile }: { profile: Profile; options: Options; setProfile: (p: Profile | null) => void }) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState("");
  const [shared, setShared] = useState(false);
  const refreshCart = useCallback(() => { api<Cart>("/cart").then(setCart).catch(() => {}); }, []);

  useEffect(() => {
    refreshCart();
    api<Order[]>("/orders").then((o) => { if (o[0] && !["DELIVERED", "CANCELLED"].includes(o[0].status)) setOrder(o[0]); }).catch(() => {});
  }, [refreshCart]);

  // While a group link is out, friends change the cart from elsewhere.
  useEffect(() => {
    if (!shared) return;
    const t = setInterval(() => { if (!document.hidden) refreshCart(); }, 4000);
    const stop = setTimeout(() => setShared(false), 30 * 60_000);
    return () => { clearInterval(t); clearTimeout(stop); };
  }, [shared, refreshCart]);

  // Live tracking: the server pushes each status change.
  useEffect(() => {
    if (!order) return;
    const abort = new AbortController();
    (async () => {
      try { for await (const o of stream<Order>(`/orders/${order.order_id}/events`, undefined, abort.signal)) setOrder(o); }
      catch { /* closed by us, or the connection dropped; the last status stays visible */ }
    })();
    return () => abort.abort();
  }, [order?.order_id]);

  const act = async (work: () => Promise<void>) => { setNotice(""); try { await work(); } catch (e) { setNotice((e as Error).message); } };
  const share = () => act(async () => {
    const { code } = await api<{ code: string }>("/group", "POST");
    const link = `${location.origin}/g/${code}`;
    setShared(true);
    try { await navigator.clipboard.writeText(link); setNotice(`Link copied: ${link}`); } catch { setNotice(`Share this link: ${link}`); }
  });

  return (
    <div className="app">
      <header>
        <strong>Twiggy Genie</strong>
        <span className="muted">{profile.diet}{profile.allergens.length ? `, no ${profile.allergens.join(", ").replaceAll("_", " ")}` : ""} · {profile.city}</span>
        <button onClick={() => setEditing(true)}>Profile</button>
        <button onClick={() => { api("/logout", "POST").catch(() => {}); token.set(null); setProfile(null); }}>Log out</button>
      </header>
      <Chat onCartChange={refreshCart} onOrder={(o) => { setOrder(o); setShared(false); }} order={order} />
      <aside>
        <section aria-live="polite">
          <h2>Your cart</h2>
          {!cart?.items.length ? <p className="muted">Empty. Ask Genie for something.</p> : (
            <>
              <p className="muted">{cart.restaurant_name} · about {cart.eta_minutes} min</p>
              <ul className="lines">
                {cart.items.map((i) => (
                  <li key={i.dish_id + i.member_id}>
                    <span><i className={`dot ${i.veg_type}`} title={i.veg_type} /> {i.name}
                      {i.member_id && <em> for {i.for_person}</em>}
                      {i.problems.map((x) => <small className="error" key={x}>{x}</small>)}</span>
                    <span className="qty">
                      {[-1, 1].map((step) => (
                        <button key={step} aria-label={`${step < 0 ? "One less" : "One more"} ${i.name}`} style={{ order: step }}
                          onClick={() => act(async () => setCart(await api<Cart>(`/cart/items/${i.dish_id}`, "PUT",
                            { quantity: i.quantity + step, member_id: i.member_id })))}>{step < 0 ? "−" : "+"}</button>
                      ))}
                      <b>{i.quantity}</b>
                    </span>
                    <span>₹{i.line_total}</span>
                  </li>
                ))}
              </ul>
              <p className="total"><span>Total</span><b>₹{cart.total}</b></p>
              {cart.over_budget && <p className="warn">Above your usual budget of ₹{cart.budget}</p>}
              {cart.notes.map((n) => <p className="warn" key={n}>{n}</p>)}
              <button onClick={share}>Invite friends to add items</button>
            </>
          )}
          {notice && <p role="status" className="notice">{notice}</p>}
        </section>
        {order && <Tracking order={order} onCancel={() => act(async () => setOrder(await api<Order>(`/orders/${order.order_id}/cancel`, "POST")))} />}
        <Connect />
      </aside>
      {editing && (
        <dialog open className="modal" onKeyDown={(e) => e.key === "Escape" && setEditing(false)}>
          <h2>Your profile</h2>
          <ProfileForm initial={profile} options={options} submitLabel="Save" onSubmit={async (p) => {
            setProfile(await api<Profile>("/me", "PUT", p)); setEditing(false); refreshCart();
          }} />
          <button onClick={() => setEditing(false)}>Close</button>
        </dialog>
      )}
    </div>
  );
}

const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
export const stageName = (s: string) => s.toLowerCase().replaceAll("_", " ");

function Tracking({ order, onCancel }: { order: Order; onCancel: () => void }) {
  const at = STAGES.indexOf(order.status);
  return (
    <section aria-live="polite">
      <h2>Order from {order.restaurant_name}</h2>
      {order.status === "CANCELLED" ? <p>Cancelled</p> : (
        <ol className="stages">{STAGES.map((s, i) => <li key={s} className={i <= at ? "done" : ""} aria-current={i === at}>{stageName(s)}</li>)}</ol>
      )}
      <p className="muted">₹{order.total} to {order.delivery_address}</p>
      {order.can_cancel && <button onClick={onCancel}>Cancel order</button>}
    </section>
  );
}

function Connect() {
  const [copied, setCopied] = useState("");
  const copy = async (what: string, text: string) => { await navigator.clipboard.writeText(text); setCopied(what); };
  return (
    <details>
      <summary>Use Twiggy from another assistant</summary>
      <p className="muted">Add this MCP server to Cursor, Claude Desktop or MCP Inspector, with your token as the bearer token. Treat the token like a password.</p>
      <button onClick={() => copy("URL", `${location.origin}/mcp`)}>Copy URL</button>{" "}
      <button onClick={() => copy("Token", token.get() ?? "")}>Copy token</button>
      {copied && <span role="status"> {copied} copied</span>}
    </details>
  );
}
