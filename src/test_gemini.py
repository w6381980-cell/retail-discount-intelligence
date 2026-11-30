"""test_gemini.py - checks the Gemini key from .env and finds a model that works right now.
    python src\\test_gemini.py
"""
import json
import os
import urllib.error
import urllib.request

import config  # loads .env

key = os.getenv("GEMINI_API_KEY", "").strip()
if not key:
    raise SystemExit("GEMINI_API_KEY is empty in .env (save the file with Ctrl+S, no spaces/quotes).")
print(f"key found: starts with '{key[:4]}', length {len(key)}")
H = {"content-type": "application/json", "x-goog-api-key": key}


def ask(model):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(url, method="POST", headers=H,
                                 data=json.dumps({"contents": [{"parts": [{"text": "Say OK in one word."}]}]}).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return True, json.load(r)["candidates"][0]["content"]["parts"][0]["text"].strip()
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode())["error"]["message"][:110]
        except Exception:
            msg = ""
        return False, f"HTTP {e.code} {msg}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=100", headers={"x-goog-api-key": key})
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        models = [m["name"].split("/")[-1] for m in json.load(r).get("models", [])
                  if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in m["name"]
                  and not any(x in m["name"] for x in ("image", "tts", "audio", "live", "embed", "robot", "computer"))]
except urllib.error.HTTPError as e:
    raise SystemExit(f"Key rejected while listing models: HTTP {e.code} {e.read().decode()[:300]}")
print("flash models your key can use:", ", ".join(models) or "(none found)")
configured = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
good = None
for m in [configured] + [x for x in models if x != configured][:6]:
    ok, msg = ask(m)
    print(f"  {m:<40} {'WORKS -> ' + msg if ok else 'failed: ' + msg}")
    if ok and good is None:
        good = m
print()
if good:
    print(f"RESULT: key is fine. Put this in .env:  GEMINI_MODEL={good}")
else:
    print("RESULT: no model answered right now (busy or limit). Wait a few minutes and run again.")