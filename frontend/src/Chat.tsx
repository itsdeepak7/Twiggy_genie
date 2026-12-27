import { FormEvent, useEffect, useRef, useState } from "react";
import { ChatEvent, Order, Preview, stream } from "./api";
import { stageName } from "./App";
import { canListen, canSpeak, speak, useListen } from "./voice";

type Tool = { kind: "tool"; id: string; name: string; args: string; result?: any; error?: boolean };
type Item =
  | { kind: "user" | "genie" | "error" | "status"; text: string }
  | { kind: "preview"; preview: Preview }
  | Tool;

const LABELS: Record<string, string> = {
  search_restaurants: "Searched restaurants", get_menu: "Read a menu", add_to_cart: "Added to cart",
  update_cart_item: "Updated the cart", view_cart: "Checked the cart", preview_order: "Prepared a preview",
  place_order: "Placed the order", track_order: "Checked the order", cancel_order: "Cancelled the order",
};
const EXAMPLES = ["Something spicy under ₹300 in 30 minutes", "Kuch halka khana hai, jaldi", "Biryani for two"];

function outcome(t: Tool) {
  if (!t.result) return "…";
  if (t.error) return t.result.message ?? "failed";
  if (t.name === "search_restaurants") return `${t.result.total_matching_dishes} dishes found`;
  if (t.result.total !== undefined && t.result.items) return `total ₹${t.result.total}`;
  return "done";
}

export function Chat({ onCartChange, onOrder, order }: { onCartChange: () => void; onOrder: (o: Order) => void; order: Order | null }) {
  const [items, setItems] = useState<Item[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [awaiting, setAwaiting] = useState(false);
  const [voiceOut, setVoiceOut] = useState(false);
  const [lang, setLang] = useState("en-IN");
  const session = useRef<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const lastStatus = useRef<string>("");
  const push = (i: Item) => setItems((old) => [...old, i]);
  const mic = useListen(lang, (t) => send(t, true), (m) => push({ kind: "status", text: m }));

  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [items]);

  // Status changes pushed by the server also appear in the conversation.
  useEffect(() => {
    if (!order) return;
    const key = order.order_id + order.status;
    if (lastStatus.current !== key) push({ kind: "status", text: `Your ${order.restaurant_name} order is ${stageName(order.status)}.` });
    lastStatus.current = key;
  }, [order]);

  async function send(message: string, spoken = false) {
    message = message.trim();
    if (!message || busy) return;
    setBusy(true); setText(""); setAwaiting(false);
    push({ kind: "user", text: message });
    let reply = "";
    try {
      for await (const e of stream<ChatEvent>("/chat", { message, session_id: session.current })) {
        if (e.type === "session") session.current = e.session_id;
        else if (e.type === "text") {
          reply += e.text;
          setItems((old) => {
            const last = old.at(-1);
            return last?.kind === "genie" ? [...old.slice(0, -1), { kind: "genie", text: last.text + e.text }] : [...old, { kind: "genie", text: e.text }];
          });
        } else if (e.type === "error") { reply = e.text; push({ kind: "error", text: e.text }); }
        else if (e.type === "tool_call") push({ kind: "tool", id: e.id, name: e.name, args: e.arguments });
        else if (e.type === "tool_result") {
          setItems((old) => old.map((i) => i.kind === "tool" && i.id === e.id && !i.result ? { ...i, result: e.result, error: e.is_error } : i));
          if (!e.is_error) {
            if (e.name === "preview_order") push({ kind: "preview", preview: e.result });
            if (e.name === "place_order" || e.name === "cancel_order") onOrder(e.result);
            if (["add_to_cart", "update_cart_item", "place_order"].includes(e.name)) onCartChange();
          }
        } else if (e.type === "done") setAwaiting(e.awaiting_confirmation);
      }
    } catch (err) {
      push({ kind: "error", text: (err as Error).message });
    } finally {
      setBusy(false);
      if (voiceOut || spoken) speak(reply, lang);
    }
  }

  return (
    <main className="chat">
      <div className="log" role="log" aria-live="polite">
        {!items.length && (
          <div className="intro">
            <h1>What would you like to eat?</h1>
            <div className="chips">{EXAMPLES.map((x) => <button key={x} className="chip" onClick={() => send(x)}>{x}</button>)}</div>
          </div>
        )}
        {items.map((i, n) => {
          if (i.kind === "tool") return (
            <details key={n} className={`tool ${i.error ? "failed" : ""}`}>
              <summary>{i.error ? `Not done: ${i.name}` : LABELS[i.name] ?? i.name} <span className="muted">{outcome(i)}</span></summary>
              <pre>{i.name}({i.args}){"\n\n"}{JSON.stringify(i.result, null, 2)}</pre>
            </details>
          );
          if (i.kind === "preview") return <PreviewCard key={n} preview={i.preview} />;
          return <p key={n} className={`msg ${i.kind}`}>{i.text}</p>;
        })}
        {busy && <p className="muted" role="status">Genie is working…</p>}
        <div ref={bottom} />
      </div>
      {awaiting && !busy && (
        <div className="confirm">
          <button className="primary" onClick={() => send("yes, place the order")}>Yes, place the order</button>
          <button onClick={() => send("no, not yet")}>Not yet</button>
        </div>
      )}
      <form className="composer" onSubmit={(e: FormEvent) => { e.preventDefault(); send(text); }}>
        <input aria-label="Message Genie" placeholder={mic.listening ? "Listening…" : "Message Genie"} value={text} maxLength={1000}
          onChange={(e) => setText(e.target.value)} />
        {canListen && <button type="button" aria-pressed={mic.listening} disabled={busy} onClick={mic.toggle}>{mic.listening ? "Stop" : "Speak"}</button>}
        <button className="primary" disabled={busy || !text.trim()}>Send</button>
      </form>
      <div className="voice">
        {canSpeak && <label><input type="checkbox" checked={voiceOut} onChange={(e) => { setVoiceOut(e.target.checked); if (!e.target.checked) speechSynthesis.cancel(); }} /> Read replies aloud</label>}
        {(canListen || canSpeak) && <label>Voice language <select value={lang} onChange={(e) => setLang(e.target.value)}><option value="en-IN">English / Hinglish</option><option value="hi-IN">हिन्दी</option></select></label>}
        {!canListen && <span className="muted">Voice input needs Chrome, Edge or Safari.</span>}
      </div>
    </main>
  );
}

function PreviewCard({ preview: p }: { preview: Preview }) {
  return (
    <section className="preview" aria-label="Order preview">
      <h2>{p.cart.restaurant_name}</h2>
      <ul>{p.cart.items.map((i) => <li key={i.dish_id + i.member_id}>{i.quantity} × {i.name}{i.member_id ? ` for ${i.for_person}` : ""} <span>₹{i.line_total}</span></li>)}</ul>
      <p className="total"><span>Total</span><b>₹{p.cart.total}</b></p>
      <p className="muted">To {p.delivery_address}, in about {p.cart.eta_minutes} min</p>
      {p.warnings.map((w) => <p className="warn" key={w}>{w} You'll be asked twice.</p>)}
    </section>
  );
}
