export type Profile = {
  email: string | null; name: string; diet: string; allergens: string[]; budget: number | null;
  city: string; locality: string; address_line: string;
};
export type Options = { cities: Record<string, string[]>; allergens: string[] };
export type CartLine = {
  dish_id: string; name: string; price: number; quantity: number; line_total: number; veg_type: string;
  allergens: string[]; for_person: string; member_id: string | null; problems: string[];
};
export type Cart = {
  restaurant_name: string | null; items: CartLine[]; total: number; eta_minutes: number | null;
  budget: number | null; over_budget: boolean; notes: string[];
};
export type Preview = {
  confirmation_id: string; cart: Cart; delivery_address: string; needs_second_confirmation: boolean; warnings: string[];
};
export type Order = {
  order_id: string; status: string; restaurant_name: string; total: number; delivery_address: string;
  eta_minutes: number; can_cancel: boolean; items: { name: string; quantity: number; eaten_by: string | null }[];
};
export type Dish = {
  dish_id: string; name: string; price: number; veg_type: string; spice_level: number; allergens: string[];
  can_order: boolean; blocked_reasons: string[];
};
export type GroupState = {
  host: string; restaurant_name: string | null; total: number;
  items: { dish_id: string; name: string; price: number; quantity: number; for_person: string; mine: boolean }[];
  member: { name: string; diet: string; allergens: string[] } | null; menu: Dish[];
};
export type ChatEvent =
  | { type: "session"; session_id: string }
  | { type: "text"; text: string }
  | { type: "error"; text: string }
  | { type: "tool_call"; id: string; name: string; arguments: string }
  | { type: "tool_result"; id: string; name: string; arguments: object; is_error: boolean; result: any }
  | { type: "done"; usage: { latency_s: number; tool_calls: number }; awaiting_confirmation: boolean };

export const token = {
  get: () => localStorage.getItem("twiggy_token"),
  set: (t: string | null) => (t ? localStorage.setItem("twiggy_token", t) : localStorage.removeItem("twiggy_token")),
};

async function request(path: string, method = "GET", body?: unknown, headers: Record<string, string> = {}, signal?: AbortSignal) {
  const t = token.get();
  const res = await fetch(`/api${path}`, {
    method, signal,
    headers: { ...(t ? { Authorization: `Bearer ${t}` } : {}), ...(body ? { "Content-Type": "application/json" } : {}), ...headers },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d: any) => `${d.loc?.at(-1)}: ${d.msg}`).join("; ") : data.detail;
    throw Object.assign(new Error(data.message ?? detail ?? `Request failed (${res.status})`), { status: res.status });
  }
  return res;
}

export async function api<T>(path: string, method = "GET", body?: unknown, headers?: Record<string, string>): Promise<T> {
  const res = await request(path, method, body, headers);
  return res.status === 204 ? (undefined as T) : res.json();
}

/** Read a server-sent event stream. fetch is used because EventSource can't send an auth header. */
export async function* stream<T>(path: string, body?: unknown, signal?: AbortSignal): AsyncGenerator<T> {
  const res = await request(path, body ? "POST" : "GET", body, {}, signal);
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop()!;
    for (const e of events) if (e.startsWith("data: ")) yield JSON.parse(e.slice(6)) as T;
  }
}
