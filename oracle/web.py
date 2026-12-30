"""Tiny local web UI: http://127.0.0.1:8090 (localhost only). Citations link to kiwix-serve (8085) or the PDF page.

python -m oracle.web [--port 8090]
"""
from __future__ import annotations

import argparse
import html
import json
import mimetypes
import os
import select
import socket
import sys
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template

import requests

from . import config
from .query import ask, iter_answer
from .store import Store

_CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

# Page templates live beside this module in oracle/templates/ (offline-first: read
# from the package directory at startup, never fetched). @@THEME@@ splices in the
# shared theme fragment; @@MAXTURNS@@/@@MAXCHARS@@ splice in the history budget from
# config; the remaining $tokens are filled per request by string.Template below.
_TPL_DIR = Path(__file__).resolve().parent / "templates"
_THEME = (_TPL_DIR / "theme.html").read_text()
PAGE = ((_TPL_DIR / "page.html").read_text()
        .replace("@@THEME@@", _THEME, 1)
        .replace("@@MAXTURNS@@", str(config.HISTORY_MAX_TURNS), 1)
        .replace("@@MAXCHARS@@", str(config.HISTORY_MAX_CHARS), 1))
MAP_PAGE = (_TPL_DIR / "map_page.html").read_text().replace("@@THEME@@", _THEME, 1)
PAGE_TPL = Template(PAGE)


IDLE = """<div class=idle>
  <p class=status>AWAITING QUERY</p>
  <p class=hints>Try
    <a href="/?q=how%20many%20drops%20of%20bleach%20per%20liter%20of%20water">bleach drops per liter</a>,
    <a href="/?q=how%20to%20make%20oral%20rehydration%20solution">oral rehydration</a>,
    or <a href="/?q=adult%20CPR%20compression%20rate%20and%20depth">adult CPR</a>.
  </p>
</div>"""


_PICKER_MODELS = ["oracle"] + (list(config.LLM_MODELS) if config.LLM_IS_LEMONADE else [])
OPENWEBUI_URL = os.environ.get(
    "ORACLE_OPENWEBUI_URL",
    "http://127.0.0.1:8095/?models=" + ",".join(_PICKER_MODELS),
)

# Vendored front-end assets for /map (MapLibre GL 5.24.2 UMD + Noto Sans glyph ranges,
# served same-origin through /static/ so the page works fully offline).
STATIC_DIR = Path(__file__).resolve().parent / "static"




class Results:
    """Last few /v1 retrievals (question, status, sources) for the CHAT side panel; thread-safe."""

    def __init__(self, keep=50):
        self.cond = threading.Condition()
        self.seq = 0
        self.keep = keep
        self.items = []

    def start(self, question, chat_id=None, message_id=None):
        rec = {"id": uuid.uuid4().hex[:12], "chat_id": chat_id, "message_id": message_id, "question": question,
               "status": "searching", "sources": [], "ts": time.time(), "elapsed": None, "error": None}
        with self.cond:
            self.items.append(rec)
            del self.items[:-self.keep]
            self._bump(rec)
        return rec

    def update(self, rec, **kw):
        with self.cond:
            rec.update(kw)
            rec["elapsed"] = round(time.time() - rec["ts"], 1)
            self._bump(rec)

    def _bump(self, rec):
        self.seq += 1
        rec["seq"] = self.seq
        self.cond.notify_all()

    def latest(self, chat_id=None):
        with self.cond:
            for rec in reversed(self.items):
                if not chat_id or rec.get("chat_id") == chat_id:
                    return json.loads(json.dumps(rec))
        return None

    def wait(self, after, timeout):
        """Block until something newer than seq `after` exists; return (seq, newest record or None)."""
        with self.cond:
            self.cond.wait_for(lambda: self.seq > after, timeout)
            seq = self.seq
            newest = max(self.items, key=lambda r: r["seq"]) if self.items else None
            return seq, (json.loads(json.dumps(newest)) if newest and newest["seq"] > after else None)


RESULTS = Results()


def _port_open(url: str) -> bool:
    u = urllib.parse.urlparse(url)
    try:
        with socket.create_connection((u.hostname or "127.0.0.1", u.port or 80), timeout=0.5):
            return True
    except OSError:
        return False


def _llm_stats() -> dict:
    """Best-effort live LLM snapshot from Lemonade for the masthead strip.

    Short timeouts and graceful nulls: the page only ever talks to this proxy, never to
    Lemonade directly, so it keeps working (showing OFFLINE) if Lemonade is down.
    """
    base = config.LLM_BASE_URL.rstrip("/")
    out = {"ok": False, "model": None, "state": "offline", "ctx": None, "busy": False,
           "tok_s": None, "live_tok_s": None, "ttft": None, "vram_used": None,
           "vram_total": None, "gpu_pct": None, "cpu_pct": None, "requests": None}
    if not config.LLM_IS_LEMONADE:
        # Plain OpenAI server: /models answers if it is serving. No load state or tok/s endpoint,
        # so report only what we actually measured (no busy/tok_s guesses).
        try:
            r = requests.get(f"{base}/models", timeout=2, headers=config.llm_headers())
            if r.status_code == 200:
                data = [m for m in r.json().get("data", []) if isinstance(m, dict) and m.get("id")]
                if data:
                    out.update(ok=True, model=data[0]["id"], state="ready",
                               ctx=data[0].get("context_length") or config.LLM_CTX_TOKENS)
        except Exception:
            pass
        return out
    try:
        health = requests.get(f"{base}/health", timeout=2, headers=config.llm_headers()).json()
    except Exception:
        return out
    out["ok"] = True
    llms = [m for m in health.get("all_models_loaded", []) if m.get("type") == "llm"]
    m = (llms or [{}])[0]
    name = m.get("model_name")
    if name:
        out["model"] = name
        ro = m.get("recipe_options") or {}
        out["ctx"] = ro.get("ctx_size") or m.get("max_context_window")
        out["busy"] = bool(m.get("is_busy") or m.get("is_streaming"))
        bhealth = (m.get("backend_health") or "").lower()
        out["state"] = "busy" if out["busy"] else ("loading" if bhealth in ("loading", "starting") else "ready")
    else:
        out["state"] = "empty"
    try:
        st = requests.get(f"{base}/stats", timeout=2, headers=config.llm_headers()).json()
        out["requests"] = st.get("request_count_total")
        out["ttft"] = round(st.get("time_to_first_token") or 0, 2) or None
        rate = st.get("tokens_per_second")
        out["tok_s"] = round(rate, 1) if rate else None
        live = (st.get("live") or {}).get("estimated_tokens_per_second")
        if live and live > 0:
            out["live_tok_s"] = round(live, 1)
            out["tok_s"] = round(live, 1)
    except Exception:
        pass
    try:
        ss = requests.get(f"{base}/system-stats", timeout=2, headers=config.llm_headers()).json()
        gpus = ss.get("gpus") or []
        g = gpus[0] if gpus else {}
        if g.get("memory_used_gb") is not None:
            out["vram_used"] = round(g["memory_used_gb"], 1)
        if g.get("memory_total_gb") is not None:
            out["vram_total"] = round(g["memory_total_gb"], 1)
        gpct = ss.get("gpu_percent")
        out["gpu_pct"] = int(round(gpct)) if gpct is not None else None
        if ss.get("cpu_percent") is not None:
            out["cpu_pct"] = int(round(ss["cpu_percent"]))
    except Exception:
        pass
    return out


def _model_options(selected: str = "") -> str:
    """Options for the CLASSIC model picker: Auto first, then every configured local model."""
    opts = [("", "Auto (loaded model)")] + (list(config.LLM_MODELS.items()) if config.LLM_IS_LEMONADE else [])
    return "".join(
        f'<option value="{html.escape(v)}"{" selected" if v == selected else ""}>{html.escape(t)}</option>'
        for v, t in opts
    )


def page_html(q: str = "", raw: bool = False, body: str | None = None, model: str = "") -> str:
    return PAGE_TPL.safe_substitute(
        q=html.escape(q),
        raw="checked" if raw else "",
        autofocus="autofocus" if not q else "",
        body=IDLE if body is None else body,
        owui=html.escape(OPENWEBUI_URL),
        model_options=_model_options(model),
    )


def public_source(source: dict) -> dict:
    """Copy a source and rewrite file: URLs plus the VERIFIED title for the web UI."""
    out = dict(source)
    out["url"] = file_url(out)
    title = out.get("title") or ""
    pinned = bool(out.get("pinned") or title.upper().startswith("VERIFIED"))
    if pinned and title.upper().startswith("VERIFIED"):
        title = title[8:].lstrip(" :—–-")
        if title:
            title = title[0].upper() + title[1:]
    out["title"] = title
    out["pinned"] = pinned
    return out


def file_url(source: dict) -> str:
    url = source["url"]
    if url.startswith("file:"):
        pu = urllib.parse.urlparse(url)
        fpath = urllib.parse.unquote(pu.path)
        fpath = fpath.lstrip("/") if config.IS_WIN else fpath
        frag = f"#{pu.fragment}" if pu.fragment else (f"#page={source['page']}" if source.get("page") else "")
        return "/file?p=" + urllib.parse.quote(fpath) + frag
    return url


def result_html(res: dict) -> str:
    items = []
    for s in res["sources"]:
        loc = f"p.{s['page']}" if s.get("page") else ""
        title = s["title"]
        pinned = bool(s.get("pinned") or title.upper().startswith("VERIFIED"))
        if pinned and title.upper().startswith("VERIFIED"):
            title = title[8:].lstrip(" :—–-")
            if title:
                title = title[0].upper() + title[1:]
        badge = "<span class=badge>VERIFIED</span> " if pinned else ""
        items.append(
            f"<li><span class=n>[{s['n']}]</span><div class=title>{badge}"
            f"<a href='{html.escape(file_url(s))}' target=_blank rel=noopener>"
            f"{html.escape(title)}</a>"
            f"<small>{html.escape(s['heading'])} · {html.escape(s['source'])} {html.escape(loc)}</small>"
            f"</div></li>"
        )
    ans = html.escape(res["answer"]) if res.get("answer") else "<i>Sources only.</i>"
    model = html.escape(res.get("model") or "-")
    return (
        f"<section class=result>"
        f"<div class=panel><div class=panel-label>ANSWER</div><div class=ans-body>{ans}</div></div>"
        f"<p class=meta>MODEL // {model}</p>"
        f"<div class=panel><div class=panel-label>SOURCES</div>"
        f"<ol class=sources>{''.join(items)}</ol></div>"
        f"</section>"
    )


def _client_closed(handler):
    """True if the browser has already dropped this request's socket.

    Uses select() so we do not flip the socket in and out of blocking mode while the
    request thread may be writing the SSE stream.
    """
    conn = getattr(handler, "connection", None)
    if conn is None:
        return True
    try:
        readable, _, _ = select.select([conn], [], [], 0)
        if not readable:
            return False
        data = conn.recv(1, socket.MSG_PEEK)
        return data == b""
    except OSError:
        return True


def _close_upstream(resps):
    for resp in list(resps):
        try:
            resp.close()
        except Exception:
            pass


MODEL_ID = "oracle"
SRC_MARK = "\n\n---\n**Sources**"
V1_MAX_BODY = 4 * 1024 * 1024


def _msg_text(m):
    """OpenAI message content is a string or a list of {type:text,text} parts."""
    c = m.get("content") if isinstance(m, dict) else None
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(str(x.get("text") or "") for x in c if isinstance(x, dict) and x.get("type") in (None, "text"))
    return ""


def _openai_split(messages):
    """Last user message is the question; earlier user/assistant turns are the conversation history."""
    turns = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        text = _msg_text(m)
        if m["role"] == "assistant" and SRC_MARK in text:  # drop the Sources block we appended earlier
            text = text.split(SRC_MARK, 1)[0]
        text = text.strip()
        if text:
            turns.append({"role": m["role"], "content": text})
    while turns and turns[-1]["role"] != "user":
        turns.pop()
    if not turns:
        return "", []
    return turns[-1]["content"], turns[:-1]


def _sources_markdown(sources, base):
    lines = []
    for s in sources or []:
        url = s.get("url") or ""
        if url.startswith("/"):
            url = base + url
        title = (s.get("title") or "source").replace("[", "(").replace("]", ")")
        head = (s.get("heading") or "").replace("[", "(").replace("]", ")")
        hl, tl = head.lower(), title.lower()
        label = f"{title} - {head}" if head and hl not in tl and tl not in hl else (head if head and tl in hl else title)
        loc = f" (p.{s['page']})" if s.get("page") else ""
        tag = " **[VERIFIED]**" if s.get("pinned") else ""
        link = f"[{label}]({url.replace(' ', '%20').replace(')', '%29')})" if url else label
        lines.append(f"{s.get('n')}. {link}{loc}{tag}")
    return (SRC_MARK + "\n\n" + "\n".join(lines) + "\n") if lines else ""


class Handler(BaseHTTPRequestHandler):
    st = None

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        b = body.encode() if isinstance(body, str) else body
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)
        except _CLIENT_GONE:
            return

    def _stream(self, q, raw, history=None, model=None):
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")  # keep-alive here would hold the socket open after the last event
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
        except _CLIENT_GONE:
            return
        stop, upstream, on_upstream = self._guard()
        try:
            events = iter_answer(q, use_llm=not raw, st=self.st, history=history,
                                 should_stop=stop.is_set, on_upstream=on_upstream,
                                 model=model or None)
            base = f"http://127.0.0.1:{self.server.server_address[1]}"
            for ev in self._tracked(q, events, base, "classic"):
                if stop.is_set():
                    break
                if ev.get("event") == "sources":
                    ev = dict(ev)
                    ev["sources"] = [public_source(s) for s in ev.get("sources") or []]
                typ = ev.get("event") or "message"
                if typ == "error":
                    typ = "fail"
                    ev = {"event": "fail", "error": ev.get("error") or "Unknown error"}
                line = f"event: {typ}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                try:
                    self.wfile.write(line.encode())
                    self.wfile.flush()
                except _CLIENT_GONE:
                    stop.set()
                    _close_upstream(upstream)
                    return
        except _CLIENT_GONE:
            stop.set()
            _close_upstream(upstream)
            return
        except Exception as e:
            if stop.is_set():
                return
            try:
                payload = json.dumps({"event": "fail", "error": str(e)}, ensure_ascii=False)
                self.wfile.write(f"event: fail\ndata: {payload}\n\n".encode())
                self.wfile.flush()
            except _CLIENT_GONE:
                return
        finally:
            stop.set()
            _close_upstream(upstream)

    def _guard(self):
        """Stop flag + upstream list; a watcher thread closes Lemonade's stream if the browser disconnects."""
        stop = threading.Event()
        upstream = []

        def on_upstream(resp):
            upstream.append(resp)
            if stop.is_set():
                _close_upstream(upstream)

        def watch():
            while not stop.wait(0.25):
                if _client_closed(self):
                    stop.set()
                    _close_upstream(upstream)
                    return

        threading.Thread(target=watch, name="oracle-sse-watch", daemon=True).start()
        return stop, upstream, on_upstream

    def _sources_stream(self):
        """SSE feed of the newest retrieval record (event: result); comments every 15 s keep it alive."""
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            seq, end = RESULTS.seq, time.time() + 1800  # EventSource reconnects after the half-hour cap
            while time.time() < end:
                seq, rec = RESULTS.wait(seq, 15)
                if rec:
                    data = json.dumps(rec, ensure_ascii=False)
                    self.wfile.write(f"id: {rec['seq']}\nevent: result\ndata: {data}\n\n".encode())
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except _CLIENT_GONE + (OSError,):
            return

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _v1_parts(self, q, history, stop, on_upstream, base, track=None, model=None):
        """Yield answer text pieces for the OpenAI endpoints: tokens, then a Markdown Sources block.

        Each call is recorded in RESULTS (keyed by Open WebUI's X-OpenWebUI-Chat-Id header when it is
        forwarded) so the CHAT side panel can show the retrieved passages live. `track` is False for Open WebUI
        background task calls (title/tags/follow-ups), which must not replace the user's last result."""
        streamed, sources, answer = False, [], None
        events = iter_answer(q, use_llm=True, st=self.st, history=history,
                             should_stop=stop.is_set, on_upstream=on_upstream,
                             model=model or None)
        if track is not False:
            events = self._tracked(q, events, base, "chat", self.headers.get("X-OpenWebUI-Chat-Id") or None,
                                   self.headers.get("X-OpenWebUI-Message-Id") or None)
        for ev in events:
            if stop.is_set():
                return
            typ = ev.get("event")
            if typ == "sources":
                sources = [public_source(s) for s in ev.get("sources") or []]
            elif typ == "token":
                streamed = True
                yield ev.get("text") or ""
            elif typ == "done":
                answer = ev.get("answer")
            elif typ == "error":
                yield f"\n\n**Error:** {ev.get('error') or 'Unknown error'}"
                return
        if stop.is_set():
            return
        if not streamed and answer:
            yield answer
        yield _sources_markdown(sources, base)

    def _tracked(self, q, events, base, origin, chat_id=None, message_id=None):
        """Pass iter_answer events through while mirroring them into RESULTS (every real query, any path)."""
        rec = RESULTS.start(q, chat_id, message_id)
        rec["origin"] = origin
        status, err = "cancelled", None
        try:
            for ev in events:
                typ = ev.get("event")
                if typ == "sources":
                    srcs = [public_source(s) for s in ev.get("sources") or []]
                    for s in srcs:
                        if (s.get("url") or "").startswith("/"):
                            s["url"] = base + s["url"]
                    RESULTS.update(rec, status="answering", sources=srcs)
                elif typ == "done":
                    status = "done"
                elif typ == "error":
                    status, err = "error", ev.get("error") or "Unknown error"
                yield ev
        except Exception as e:
            status, err = "error", str(e)
            raise
        finally:
            RESULTS.update(rec, status=status, error=err)

    def _v1_chat(self, payload):
        msgs = payload.get("messages")
        q, history = _openai_split(msgs) if isinstance(msgs, list) else ("", [])
        if not q:
            return self._json(400, {"error": {"message": "messages must end with a user message", "type": "invalid_request_error"}})
        req_model = str(payload.get("model") or MODEL_ID)
        if req_model == MODEL_ID:
            model = None          # auto: use whatever Lemonade has loaded
        elif req_model in config.LLM_MODELS:
            model = req_model     # explicit local model: load it if needed
        else:
            choices = ", ".join([MODEL_ID] + list(config.LLM_MODELS))
            return self._json(404, {"error": {"message": f"unknown model {req_model!r}; use one of: {choices}",
                                              "type": "invalid_request_error"}})
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        cid, created = "chatcmpl-" + uuid.uuid4().hex[:24], int(time.time())
        # Open WebUI background tasks (titles, tags, follow-ups, search queries) arrive as "### Task:" prompts
        track = False if any("### Task:" in _msg_text(m) for m in (msgs if isinstance(msgs, list) else []) if isinstance(m, dict)) else None

        def chunk(delta, finish=None):
            return {"id": cid, "object": "chat.completion.chunk", "created": created, "model": req_model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}

        if not payload.get("stream"):
            stop, upstream, on_up = self._guard()
            try:
                text = "".join(self._v1_parts(q, history, stop, on_up, base, track, model=model))
            finally:
                stop.set()
                _close_upstream(upstream)
            if stop.is_set() and not text:
                return
            return self._json(200, {
                "id": cid, "object": "chat.completion", "created": created, "model": req_model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
        except _CLIENT_GONE:
            return
        stop, upstream, on_up = self._guard()

        def emit(obj):
            self.wfile.write(("data: " + (obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)) + "\n\n").encode())
            self.wfile.flush()

        try:
            emit(chunk({"role": "assistant", "content": ""}))
            for piece in self._v1_parts(q, history, stop, on_up, base, track, model=model):
                if piece:
                    emit(chunk({"content": piece}))
            if not stop.is_set():
                emit(chunk({}, "stop"))
                emit("[DONE]")
        except _CLIENT_GONE:
            stop.set()
        except Exception as e:
            if not stop.is_set():
                try:
                    emit(chunk({"content": f"\n\n**Error:** {e}"}))
                    emit(chunk({}, "stop"))
                    emit("[DONE]")
                except _CLIENT_GONE:
                    pass
        finally:
            stop.set()
            _close_upstream(upstream)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path == "/file":  # serve a PDF from the corpus only
            p = Path(qs.get("p", [""])[0]).resolve()
            if (config.CORPUS.resolve() in p.parents or config.REFERENCE.resolve() in p.parents) and p.is_file():
                ctype = (
                    "text/plain; charset=utf-8"
                    if p.suffix == ".md"
                    else (mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                )
                return self._send(200, p.read_bytes(), ctype)
            return self._send(404, "not found")
        if u.path in ("/v1/models", "/v1/models/"):
            data = [{"id": MODEL_ID, "object": "model", "created": 0, "owned_by": "oracle"}]
            if config.LLM_IS_LEMONADE:
                data += [{"id": name, "object": "model", "created": 0, "owned_by": "oracle"}
                         for name in config.LLM_MODELS]
            return self._json(200, {"object": "list", "data": data})
        if u.path == "/api/last-sources":
            return self._json(200, {"seq": RESULTS.seq, "result": RESULTS.latest(qs.get("chat_id", [""])[0] or None)})
        if u.path == "/api/sources-stream":
            return self._sources_stream()
        if u.path == "/api/openwebui":
            return self._json(200, {"url": OPENWEBUI_URL, "up": _port_open(OPENWEBUI_URL)})
        if u.path == "/api/llm-stats":
            return self._json(200, _llm_stats())
        if u.path == "/api/stream":
            return self._stream(qs.get("q", [""])[0].strip(), "raw" in qs,
                                model=qs.get("model", [""])[0].strip() or None)
        if u.path == "/api/ask":
            res = ask(qs.get("q", [""])[0], use_llm="raw" not in qs, st=self.st,
                      model=qs.get("model", [""])[0].strip() or None)
            return self._send(200, json.dumps(res, indent=2), "application/json")
        if u.path == "/map":
            return self._send(200, MAP_PAGE)
        if u.path == "/api/map-status":
            return self._json(200, {"tiles": _port_open(config.MAPS_URL),
                                    "routing": _port_open(config.VALHALLA_URL)})
        if u.path.startswith("/map/tiles/"):
            # /map/tiles/{z}/{x}/{y}.mvt -> the local pmtiles server (same origin as the page,
            # so the browser never needs CORS or a second host).
            parts = u.path.rstrip("/").split("/")
            if (len(parts) == 6 and parts[1] == "map" and parts[2] == "tiles"
                    and parts[4].isdigit() and parts[5].endswith(".mvt") and parts[5][:-4].isdigit()):
                z, x, y = parts[3], parts[4], parts[5][:-4]
                try:
                    r = requests.get(f"{config.MAPS_URL}/us/{z}/{x}/{y}.mvt", timeout=30)
                except requests.RequestException:
                    return self._send(502, "tile server unreachable", "text/plain; charset=utf-8")
                if r.status_code != 200:
                    return self._send(r.status_code, "tile not found", "text/plain; charset=utf-8")
                # decompress on the way through (requests already gunzipped r.content);
                # tiles only change when the basemap is rebuilt, so browsers may cache them
                return self._send(200, r.content, r.headers.get("Content-Type") or "application/x-protobuf",
                                  {"Cache-Control": "public, max-age=604800"})
            return self._send(404, "not found")
        if u.path.startswith("/static/"):
            rel = urllib.parse.unquote(u.path[len("/static/"):]).lstrip("/")
            p = (STATIC_DIR / rel).resolve()
            if p != STATIC_DIR and STATIC_DIR in p.parents and p.is_file():
                ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
                if p.suffix == ".js":
                    ctype = "text/javascript; charset=utf-8"
                elif p.suffix == ".pbf":
                    ctype = "application/x-protobuf"
                return self._send(200, p.read_bytes(), ctype)
            return self._send(404, "not found")
        q = qs.get("q", [""])[0].strip()
        model = qs.get("model", [""])[0].strip()
        body = None
        if q and "go" in qs:  # no-JS fallback: one blocking render, same as before
            try:
                body = result_html(ask(q, use_llm="raw" not in qs, st=self.st, model=model or None))
            except Exception as e:
                body = f"<p class='warn panel'>ERROR // {html.escape(str(e))}</p>"
        elif q:
            body = ""  # JS starts the live query; do not block this request on the model
        self._send(200, page_html(q, "raw" in qs, body, model))

    def do_POST(self):
        # chat follow-ups arrive as JSON {q, raw, history}; GET /api/stream stays for one-shot queries
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/v1/chat/completions", "/v1/chat/completions/"):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > V1_MAX_BODY:
                    raise ValueError("bad length")
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("bad body")
            except Exception:
                return self._json(400, {"error": {"message": "bad request", "type": "invalid_request_error"}})
            return self._v1_chat(body)
        if u.path == "/map/route":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 8192:
                    raise ValueError("bad length")
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("bad body")
            except Exception:
                return self._json(400, {"error": {"message": "bad request", "type": "invalid_request_error"}})
            body.setdefault("shape_format", "geojson")  # ignored by valhalla 3.5.1 (always polyline6);
            # harmless: the client decodes polyline6 itself as a fallback.
            try:
                r = requests.post(config.VALHALLA_URL + "/route", json=body, timeout=60)
            except requests.RequestException:
                return self._json(502, {"error": {"message": "routing engine unreachable",
                                                  "type": "server_error"}})
            ctype = r.headers.get("Content-Type") or "application/json"
            return self._send(r.status_code if r.status_code < 500 else 502, r.content, ctype)
        if u.path != "/api/stream":
            return self._send(405, "method not allowed", "text/plain; charset=utf-8")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 65536:
                raise ValueError("bad length")
            payload = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("bad body")
        except Exception:
            return self._send(400, "bad request", "text/plain; charset=utf-8")
        q = str(payload.get("q") or "").strip()
        raw = bool(payload.get("raw"))
        model = str(payload.get("model") or "").strip()
        history = payload.get("history")
        if not isinstance(history, list):
            history = None
        self._stream(q, raw, history=history, model=model or None)


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        typ = sys.exc_info()[0]
        if typ and issubclass(typ, _CLIENT_GONE):
            return
        super().handle_error(request, client_address)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=config.WEB_PORT)
    a = ap.parse_args()
    Handler.st = Store(readonly=True)
    srv = Server(("127.0.0.1", a.port), Handler)
    print(f"Oracle web UI on http://127.0.0.1:{a.port} (localhost only)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
