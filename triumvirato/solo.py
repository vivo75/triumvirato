"""Un modello da solo: inoltro dei tool del client e conversione dei formati.

Internamente una risposta è un dict: text, calls (lista di {id, name, arguments}, con
arguments come stringa JSON), finish ("stop", "tool", "length") e usage (input, output).
"""
import json
import re


class BadRequest(Exception):
    pass


def reply_of(text="", calls=(), finish="stop", usage=(0, 0)):
    return {"text": text, "calls": list(calls), "finish": finish,
            "usage": {"input": usage[0], "output": usage[1]}}


def uses_client_tools(body):
    """Vero se la richiesta va inoltrata: offre tool, o la storia ne contiene."""
    if body.get("tools"):
        return True
    for m in body.get("messages") or []:
        if m.get("role") == "tool" or m.get("tool_calls"):
            return True
        content = m.get("content")
        if isinstance(content, list) and any(
                isinstance(b, dict) and b.get("type") in ("tool_use", "tool_result")
                for b in content):
            return True
    return False


def _text(content):
    if content is None or isinstance(content, str):
        return content or ""
    if not all(isinstance(b, dict) and b.get("type") == "text" for b in content):
        raise BadRequest("sono supportati solo contenuti testuali")
    return "\n".join(b["text"] for b in content)


def _message_to_openai(m):
    role, content = m.get("role"), m.get("content")
    if role not in ("user", "assistant", "system"):
        raise BadRequest(f"ruolo non supportato: {role}")
    if not isinstance(content, list):
        return [{"role": role, "content": content or ""}]
    texts, calls, results = [], [], []
    for b in content:
        kind = b.get("type")
        if kind == "text":
            texts.append(b["text"])
        elif kind == "tool_use":
            calls.append({"id": b["id"], "type": "function", "function": {
                "name": b["name"], "arguments": json.dumps(b.get("input") or {})}})
        elif kind == "tool_result":
            result = _text(b.get("content"))
            if b.get("is_error"):
                result = f"[error] {result}"
            results.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": result})
        elif kind not in ("thinking", "redacted_thinking"):
            raise BadRequest(f"contenuto non supportato: {kind}")
    if calls:
        return results + [{"role": role, "content": "\n".join(texts), "tool_calls": calls}]
    # I risultati devono seguire subito la chiamata, prima di altro testo.
    if texts or not results:
        results.append({"role": role, "content": "\n".join(texts)})
    return results


def anthropic_to_openai(body):
    messages = []
    if body.get("system"):
        messages.append({"role": "system", "content": _text(body["system"])})
    for m in body.get("messages") or []:
        messages += _message_to_openai(m)
    out = {"messages": messages}
    for key in ("max_tokens", "temperature", "top_p", "top_k"):
        if key in body:
            out[key] = body[key]
    if body.get("stop_sequences"):
        out["stop"] = body["stop_sequences"]
    # I tool senza schema sono quelli eseguiti dal servizio di Anthropic: qui non esistono.
    tools = [{"type": "function", "function": {
        "name": t["name"], "description": t.get("description", ""),
        "parameters": t["input_schema"]}} for t in body.get("tools") or [] if "input_schema" in t]
    if tools:
        out["tools"] = tools
        choice = body.get("tool_choice") or {}
        kind = choice.get("type", "auto")
        out["tool_choice"] = (
            {"type": "function", "function": {"name": choice["name"]}} if kind == "tool"
            else {"any": "required"}.get(kind, kind))
        if choice.get("disable_parallel_tool_use"):
            out["parallel_tool_calls"] = False
    return out


def request_for(backend, body, anthropic, default_max_tokens):
    """Il corpo da inviare al backend per una richiesta inoltrata."""
    if backend.mode == "cli":
        raise BadRequest(f'{backend.name}: i tool richiedono mode = "server"')
    if not body.get("messages"):
        raise BadRequest("messages è vuoto")
    if body.get("n", 1) != 1:
        raise BadRequest("n > 1 non è supportato")
    if anthropic == (backend.api == "anthropic"):
        out = {k: v for k, v in body.items() if k not in ("stream", "stream_options")}
    elif anthropic:
        try:
            out = anthropic_to_openai(body)
        except (KeyError, TypeError, AttributeError) as e:
            raise BadRequest(f"richiesta non valida: {e!r}") from e
    else:
        raise BadRequest(f"{backend.name} parla l'API Anthropic: usare /v1/messages")
    if not (out.get("max_tokens") or out.get("max_completion_tokens")):
        out["max_tokens"] = default_max_tokens
    # Come in una generazione: i parametri del config prevalgono.
    out.update({"model": backend.model, **backend.extra_body,
                **backend.phase_body.get("generate", {})})
    return out


def _clean(text):
    # Alcuni modelli lasciano il ragionamento nel contenuto.
    return re.sub(r"^.*?</think>", "", text or "", count=1, flags=re.S).strip()


def parse_response(backend, r):
    """La risposta del backend in forma neutra; KeyError e simili se è malformata."""
    usage = r.get("usage") or {}
    if backend.api == "anthropic":
        content = r["content"]
        calls = [{"id": c["id"], "name": c["name"], "arguments": json.dumps(c.get("input") or {})}
                 for c in content if c.get("type") == "tool_use"]
        text = "".join(c.get("text", "") for c in content if c.get("type") == "text")
        length = r.get("stop_reason") == "max_tokens"
        tokens = (usage.get("input_tokens", 0), usage.get("output_tokens", 0))
    else:
        choice = r["choices"][0]
        msg = choice["message"]
        calls = [{"id": c.get("id") or f"call_{n}", "name": c["function"]["name"],
                  "arguments": c["function"]["arguments"] or "{}"}
                 for n, c in enumerate(msg.get("tool_calls") or [])]
        text = msg.get("content")
        length = choice.get("finish_reason") == "length"
        tokens = (usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
    for c in calls:
        json.loads(c["arguments"])   # ValueError: meglio fallire qui che nel client
    finish = "tool" if calls else "length" if length else "stop"
    return reply_of(_clean(text), calls, finish, tokens)
