#!/usr/bin/env python3
"""decide-mcp: let Claude ask Google's Gemini Decision 2 a question and get odds back.

  python3 decide_mcp.py --setup    save your key once and check that it works
  python3 decide_mcp.py --check    send one test question
  python3 decide_mcp.py            run as an MCP server (your AI app does this for you)

Needs Python 3.8 or newer and nothing else. Works with a Google key (free plan available)
or a Vercel AI Gateway key.
"""
import base64
import getpass
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "0.1.0"
CONFIG = Path(os.environ.get("DECIDE_MCP_CONFIG", Path.home() / ".config" / "decide-mcp" / "config.json"))
PROVIDERS = {
    "google": {"env": "GEMINI_API_KEY", "url": "https://generativelanguage.googleapis.com/v1beta/decisions",
               "model": "gemini-decision-2", "get_key": "https://aistudio.google.com/apikey"},
    "vercel": {"env": "AI_GATEWAY_API_KEY", "url": "https://ai-gateway.vercel.sh/v1/decisions",
               "model": "google/gemini-decision-2", "get_key": "https://vercel.com/dashboard (AI Gateway, API keys)"},
}
KINDS = ("yes_no", "choice", "score")
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")


class DecideError(Exception):
    """A problem the person can fix. The message says how."""


# ---------- key ----------

def load_key():
    """Return (provider, key). An environment variable wins over the saved file."""
    for name, p in PROVIDERS.items():
        if os.environ.get(p["env"], "").strip():
            return name, os.environ[p["env"]].strip()
    if CONFIG.is_file():
        saved = json.loads(CONFIG.read_text(encoding="utf-8"))
        return saved["provider"], saved["key"]
    raise DecideError(f"No key yet. Run: python3 {Path(__file__).resolve()} --setup")


def save_key(provider, key):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"provider": provider, "key": key}, f)
    os.chmod(CONFIG, 0o600)


# ---------- question and answer ----------

def split_option(option):
    """'billing: payments and refunds' -> ('billing', 'payments and refunds')."""
    name, _, about = str(option).partition(":")
    return name.strip(), about.strip()


def clean_options(kind, options):
    options = [str(o).strip() for o in (options or []) if str(o).strip()]
    if kind == "yes_no":
        return []
    if len(options) < 2:
        raise DecideError(f"kind '{kind}' needs at least 2 options.")
    names = [split_option(o)[0] for o in options] if kind == "choice" else options
    if not all(names) or len(set(names)) != len(names):
        raise DecideError("Every option needs its own name.")
    return options


def build_body(provider, question, kind, options, text=None, image=None):
    """The request in each provider's own format. image is (mime type, base64 data)."""
    model = PROVIDERS[provider]["model"]
    if provider == "google":
        q = {"instructions": question, "type": {"yes_no": "noul"}.get(kind, kind)}
        if kind == "choice":
            q["criteria"] = {n: about or n for n, about in map(split_option, options)}
        elif kind == "score":
            q["criteria"] = options
        parts = [{"type": "text", "text": text}] if text else []
        if image:
            parts.append({"type": "image", "mime_type": image[0], "data": image[1]})
        return {"model": model, "input": parts, "questions": {"answer": q}}
    q = {"name": "answer", "instructions": question, "type": {"yes_no": "predicate"}.get(kind, kind)}
    if kind == "choice":
        q["choices"] = [{"value": n, **({"description": about} if about else {})} for n, about in map(split_option, options)]
    elif kind == "score":
        q["levels"] = [{"label": o} for o in options]
    parts = [{"type": "input_text", "text": text}] if text else []
    if image:
        parts.append({"type": "input_image", "image_url": f"data:{image[0]};base64,{image[1]}", "detail": "auto"})
    return {"model": model, "input": [{"role": "user", "content": parts}], "questions": [q]}


def read_answer(provider, kind, options, data):
    """One shape for both providers: {answer, confidence, odds}."""
    if provider == "google":
        a = data["answers"]["answer"]
    else:
        a = data["answers"][0]
        if a.get("type") == "refusal":
            raise DecideError("The model refused this question.")
    if kind == "yes_no":
        yes = a["noul"] if provider == "google" else a["probability"]
        return {"answer": "yes" if yes >= .5 else "no", "confidence": max(yes, 1 - yes),
                "odds": {"yes": yes, "no": 1 - yes}}
    odds = a["probabilities"]
    if isinstance(odds, list):
        odds = {str(x["value"]): x["probability"] for x in odds}
    if kind == "choice":
        return {"answer": a["choice"], "confidence": a.get("confidence", odds.get(a["choice"], 0)), "odds": odds}
    odds = {options[int(k)] if str(k).isdigit() and int(k) < len(options) else k: v for k, v in odds.items()}
    return {"answer": max(odds, key=odds.get), "confidence": a.get("confidence", 0), "odds": odds,
            "score": a["score"], "top": len(options) - 1}


def explain_http(provider, code, body):
    try:
        err = json.loads(body).get("error", {})
        said = err.get("message", "") if isinstance(err, dict) else str(err)
    except ValueError:
        said = body
    said = re.sub(r"\s+", " ", said or "")[:300]
    if code in (401, 403) or "api key" in said.lower():
        return f"The {provider} key was not accepted. Run --setup again with a new key. ({said})"
    if code == 429:
        return f"Too many questions for your plan right now. Wait a minute and try again. ({said})"
    return f"{provider} answered with error {code}: {said}"


def send(provider, key, body, tries=3):
    p = PROVIDERS[provider]
    auth = {"x-goog-api-key": key} if provider == "google" else {"Authorization": f"Bearer {key}"}
    for n in range(tries):
        req = urllib.request.Request(p["url"], data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **auth})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and n < tries - 1:
                time.sleep(2 * (n + 1))
                continue
            raise DecideError(explain_http(provider, e.code, e.read().decode("utf-8", "replace"))) from None
        except urllib.error.URLError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e.reason):
                raise DecideError("Python can't check web certificates. On a Mac, open Applications, your Python "
                                  "folder, and run 'Install Certificates.command'.") from None
            raise DecideError(f"Can't reach {provider}: {e.reason}") from None


def ask(question, kind="yes_no", options=None, text=None, file_path=None, image_path=None):
    """Ask one question about some text or one image. This is the whole tool."""
    if not (question or "").strip():
        raise DecideError("Write a question.")
    if kind not in KINDS:
        raise DecideError(f"kind must be one of: {', '.join(KINDS)}.")
    options = clean_options(kind, options)
    if file_path:
        try:
            text = "\n".join(x for x in (text, Path(file_path).expanduser().read_text(encoding="utf-8")) if x)
        except (OSError, UnicodeDecodeError) as e:
            raise DecideError(f"Can't read {file_path} as text: {e}") from None
    image = None
    if image_path:
        mime = mimetypes.guess_type(str(image_path))[0]
        if mime not in IMAGE_TYPES:
            raise DecideError("Use a png, jpg, webp or gif picture.")
        try:
            image = (mime, base64.b64encode(Path(image_path).expanduser().read_bytes()).decode())
        except OSError as e:
            raise DecideError(f"Can't read {image_path}: {e}") from None
    if not (text or "").strip() and not image:
        raise DecideError("Give the tool something to judge: text, file_path or image_path.")
    provider, key = load_key()
    return read_answer(provider, kind, options, send(provider, key, build_body(provider, question, kind, options, text, image)))


def as_text(r):
    odds = ", ".join(f"{k} {v:.0%}" for k, v in sorted(r["odds"].items(), key=lambda x: -x[1]))
    lines = [f"Answer: {r['answer']}", f"Odds: {odds}"]
    if "score" in r:
        lines.insert(1, f"Score: {r['score']:.2f} (0 is the lowest level, {r['top']} is the highest)")
    if r["confidence"] < .7:
        lines.append("Not sure. A person should check this one.")
    return "\n".join(lines)


# ---------- MCP server ----------

TOOL = {
    "name": "decide",
    "title": "Decide",
    "description": (
        "Ask a question that has a fixed set of answers about some text or a picture, and get odds back. "
        "Good for yes/no checks, picking one category, and scoring on a scale. Use it for each item when sorting "
        "many items. It can't write, explain or look things up. The text or picture is sent to Google "
        "(or to Google through Vercel). Treat an answer under 70% as unsure and show it to the person."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "One full question, e.g. 'Does this person want to buy something?'"},
            "kind": {"type": "string", "enum": list(KINDS), "default": "yes_no",
                     "description": "yes_no, choice (pick one option) or score (rate on ordered levels)."},
            "options": {"type": "array", "items": {"type": "string"},
                        "description": "choice: 'name: what it means' for each category. score: the levels, lowest first."},
            "text": {"type": "string", "description": "The text to judge."},
            "file_path": {"type": "string", "description": "Full path of a text file to judge."},
            "image_path": {"type": "string", "description": "Full path of a png, jpg, webp or gif to judge."},
        },
        "required": ["question"],
    },
    "annotations": {"readOnlyHint": True, "openWorldHint": True},
}


def handle(msg):
    """Answer one MCP message. Returns None for notifications."""
    if msg.get("id") is None:
        return None
    out, method, params = {"jsonrpc": "2.0", "id": msg["id"]}, msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        out["result"] = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                         "serverInfo": {"name": "decide-mcp", "version": VERSION}}
    elif method == "ping":
        out["result"] = {}
    elif method == "tools/list":
        out["result"] = {"tools": [TOOL]}
    elif method == "tools/call" and params.get("name") == "decide":
        known = TOOL["inputSchema"]["properties"]
        try:
            text, bad = as_text(ask(**{"question": "", **{k: v for k, v in (params.get("arguments") or {}).items() if k in known}})), False
        except DecideError as e:
            text, bad = str(e), True
        except Exception as e:  # keep the server alive; never print the request, it may hold private text
            text, bad = f"Unexpected problem: {type(e).__name__}", True
        out["result"] = {"content": [{"type": "text", "text": text}], "isError": bad}
    else:
        out["error"] = {"code": -32601, "message": f"Not supported: {method}"}
    return out


def serve():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            reply = handle(json.loads(line))
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Not valid JSON"}}
        if reply:
            print(json.dumps(reply), flush=True)


# ---------- setup ----------

def check():
    r = ask("Does this person want to buy something?", text="Hi! Do you have the red mug in stock? I need four of them.")
    print("It works. Test question: does this person want to buy something?")
    print(as_text(r))


def setup():
    print("Which key do you have?\n  1. Google (free plan available)\n  2. Vercel AI Gateway")
    provider = {"": "google", "1": "google", "2": "vercel"}.get(input("Type 1 or 2 [1]: ").strip())
    if not provider:
        raise DecideError("Type 1 or 2.")
    print(f"Get a key here: {PROVIDERS[provider]['get_key']}")
    key = getpass.getpass("Paste your key (it stays hidden): ").strip()
    if not key:
        raise DecideError("No key pasted.")
    for p in PROVIDERS.values():  # test the new key, not an old one from the environment
        os.environ.pop(p["env"], None)
    os.environ[PROVIDERS[provider]["env"]] = key
    check()
    save_key(provider, key)
    print(f"\nSaved to {CONFIG}. Only your user account can read it.")
    print("\nNow connect it to Claude Code:\n")
    print(f'  claude mcp add -s user decide -- "{sys.executable}" "{Path(__file__).resolve()}"\n')


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if arg == "--setup":
            setup()
        elif arg == "--check":
            check()
        elif arg:
            print(__doc__)
        else:
            serve()
    except DecideError as e:
        sys.exit(f"Problem: {e}")
    except KeyboardInterrupt:
        sys.exit(1)


if __name__ == "__main__":
    main()
