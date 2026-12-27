"""Genie's agent loop: model -> tool calls over MCP -> model, until it answers in text."""
import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from openai import APIConnectionError, APIStatusError, AsyncOpenAI, RateLimitError
from sqlalchemy import select

from ..config import settings
from ..db import SessionLocal
from ..models import ChatMessage, ChatSession, User
from .gate import Gate
from .prompt import system_prompt

log = logging.getLogger("genie")
MAX_STEPS = 10
HISTORY_TURNS = 8
RETRY_WAITS = (2, 5, 12, 25)
NOT_APPROVED = {"code": "USER_HAS_NOT_CONFIRMED",
                "message": "Blocked: the user has not said a clear yes to a preview they were shown.",
                "next_step": "Call preview_order if needed, summarise it, ask for a yes, and stop."}

_client: AsyncOpenAI | None = None


def llm() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url,
                              max_retries=0, timeout=60)
    return _client


def _simplify(schema):
    """Pydantic writes optional fields as anyOf[X, null]; LLM APIs prefer plain X."""
    if isinstance(schema, list):
        return [_simplify(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    if "anyOf" in schema:
        real = [s for s in schema["anyOf"] if s.get("type") != "null"]
        if len(real) == 1:
            schema = {**{k: v for k, v in schema.items() if k != "anyOf"}, **real[0]}
    return {k: ({name: _simplify(p) for name, p in v.items()} if k == "properties" else _simplify(v))
            for k, v in schema.items() if k not in ("title", "default", "additionalProperties")}


def _merge_tool_deltas(calls: list[dict], deltas) -> None:
    """Join streamed fragments. Unknown fields are kept: Gemini attaches thought
    signatures to tool calls and may reject later turns that lack them."""
    for delta in deltas:
        part = delta.model_dump(exclude_none=True)
        index = part.pop("index", None)
        starts_new = bool(part.get("id")) and all(c.get("id") != part["id"] for c in calls)
        if index is not None and index < len(calls) and not (starts_new and calls[index].get("id")):
            call = calls[index]
        elif starts_new or not calls:
            call = {"type": "function", "function": {"name": "", "arguments": ""}}
            calls.append(call)
        else:
            call = calls[-1]
        fn = part.pop("function", {})
        call["function"]["name"] += fn.get("name") or ""
        call["function"]["arguments"] += fn.get("arguments") or ""
        call.update({k: v for k, v in part.items() if v})


async def _open_stream(messages, tools, usage):
    """Start a completion, waiting out rate limits. Waits are recorded so evals can report them."""
    for wait in (*RETRY_WAITS, None):
        try:
            return await llm().chat.completions.create(
                model=settings.llm_model, messages=messages, tools=tools, temperature=0.2,
                stream=True, stream_options={"include_usage": True})
        except (RateLimitError, APIConnectionError, APIStatusError) as e:
            retryable = not isinstance(e, APIStatusError) or e.status_code == 429 or e.status_code >= 500
            if wait is None or not retryable:
                raise
            usage["retries"] += 1
            usage["retry_wait_s"] += wait
            await asyncio.sleep(wait)


def _load(session_id: str) -> tuple[list[dict], str | None]:
    with SessionLocal() as db:
        rows = list(db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id)
                               .order_by(ChatMessage.id)))
        history = [r.message for r in rows]
        starts = [i for i, m in enumerate(history) if m["role"] == "user"]
        if len(starts) > HISTORY_TURNS:
            history = history[starts[-HISTORY_TURNS]:]  # cut at a turn start, never mid tool call
        return history, db.get(ChatSession, session_id).pending_confirmation


def _set_pending(session_id: str, confirmation_id: str | None) -> None:
    with SessionLocal() as db:
        db.get(ChatSession, session_id).pending_confirmation = confirmation_id
        db.commit()


def _save(session_id: str, messages: list[dict], pending: str | None) -> None:
    with SessionLocal() as db:
        db.add_all(ChatMessage(session_id=session_id, message=m) for m in messages)
        db.get(ChatSession, session_id).pending_confirmation = pending
        db.commit()


async def _call_tool(mcp: Client, gate: Gate, name: str, raw_args: str) -> tuple[dict, bool, dict]:
    """Run one tool. Returns (result, is_error, arguments actually used)."""
    try:
        args = json.loads(raw_args or "{}")
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        return {"code": "BAD_INPUT", "message": "Arguments were not a JSON object."}, True, {}
    args = {k: v for k, v in args.items() if v is not None}

    if name == "place_order":
        approved = gate.take_approval()
        if not approved:
            return NOT_APPROVED, True, args
        # Use the id the user approved, whatever id the model typed.
        args = {"confirmation_id": approved}

    result = await mcp.call_tool(name, args)
    text = "".join(getattr(c, "text", "") for c in result.content)
    data = result.structured_content
    if result.is_error or data is None:
        start = text.find("{")  # the SDK may prefix the message with "Error executing tool"
        try:
            data = json.loads(text[start:]) if start >= 0 else {"message": text}
        except ValueError:
            data = {"message": text}
    if name == "preview_order" and not result.is_error:
        gate.next_pending = data["confirmation_id"]
    elif data.get("code") == "NEEDS_SECOND_CONFIRMATION":
        gate.next_pending = data["confirmation_id"]
    elif name in ("add_to_cart", "update_cart_item") and not result.is_error:
        gate.next_pending = None  # the preview no longer matches the cart
    return data, result.is_error, args


async def run_turn(user: User, token: str, session_id: str, message: str) -> AsyncIterator[dict]:
    """Handle one user message, yielding events for the UI as they happen."""
    started = time.monotonic()
    usage = {"input_tokens": 0, "output_tokens": 0, "tool_calls": 0, "retries": 0, "retry_wait_s": 0,
             "model": settings.llm_model, "finish_reasons": []}
    history, pending = await asyncio.to_thread(_load, session_id)
    gate = Gate(pending, message)
    # A yes is spent as soon as it is read, so a crash or a parallel request can't reuse it.
    await asyncio.to_thread(_set_pending, session_id, None)
    new: list[dict] = [{"role": "user", "content": message}]
    try:
        async with (httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http,
                    Client(streamable_http_client(settings.mcp_url, http_client=http)) as mcp):
            tools = [{"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": _simplify(t.input_schema)}}
                for t in (await mcp.list_tools()).tools]

            for _ in range(MAX_STEPS):
                messages = [{"role": "system", "content": system_prompt(user)}, *history, *new]
                text, calls, counted = "", [], None
                stream = await _open_stream(messages, tools, usage)
                async for chunk in stream:
                    if chunk.usage:
                        counted = chunk.usage  # cumulative, so the last one wins
                    if not chunk.choices:
                        continue
                    if chunk.choices[0].finish_reason:
                        usage["finish_reasons"].append(chunk.choices[0].finish_reason)
                    delta = chunk.choices[0].delta
                    if delta.content:
                        text += delta.content
                        yield {"type": "text", "text": delta.content}
                    if delta.tool_calls:
                        _merge_tool_deltas(calls, delta.tool_calls)
                if counted:
                    usage["input_tokens"] += counted.prompt_tokens or 0
                    # total - prompt also counts thinking tokens, which are billed as output
                    usage["output_tokens"] += (counted.total_tokens or 0) - (counted.prompt_tokens or 0)

                if not calls:
                    if not text:
                        text = "Sorry, I didn't catch that. What would you like to eat?"
                        yield {"type": "text", "text": text}
                    new.append({"role": "assistant", "content": text})
                    break

                for n, call in enumerate(calls):
                    call.setdefault("id", f"call_{len(new)}_{n}")
                new.append({"role": "assistant", "content": text or None, "tool_calls": calls})
                for call in calls:
                    name = call["function"]["name"]
                    usage["tool_calls"] += 1
                    yield {"type": "tool_call", "id": call["id"], "name": name,
                           "arguments": call["function"]["arguments"]}
                    data, is_error, args = await _call_tool(mcp, gate, name, call["function"]["arguments"])
                    new.append({"role": "tool", "tool_call_id": call["id"],
                                "content": json.dumps(data, ensure_ascii=False)})
                    yield {"type": "tool_result", "id": call["id"], "name": name, "arguments": args,
                           "is_error": is_error, "result": data}
            else:
                text = "That took more steps than I allow myself. Could you narrow the request down?"
                new.append({"role": "assistant", "content": text})
                yield {"type": "text", "text": text}
    except Exception as e:  # shown to the user as a plain message; details go to the log
        log.exception("chat turn failed")
        busy = isinstance(e, RateLimitError)
        text = ("I'm getting too many requests right now. Please try again in a minute." if busy
                else "Something went wrong on my side. Check your orders before trying again.")
        # Keep only the plain exchange: a half-finished tool call would break the next turn.
        new = [new[0], {"role": "assistant", "content": text}]
        yield {"type": "error", "text": text, "kind": type(e).__name__}
    await asyncio.to_thread(_save, session_id, new, gate.next_pending)
    usage["latency_s"] = round(time.monotonic() - started, 2)
    yield {"type": "done", "usage": usage, "awaiting_confirmation": gate.next_pending is not None}
