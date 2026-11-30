"""summary.py - plain-English executive summary built only from verified numbers.

This deterministic version cannot invent a number. An AI (LLM) version can be added later:
it must receive the same numbers and its output must pass `check_numbers` before it is shown.
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parents[2] / "reports" / "output" / "ai_summary.json"
_mem = {}
_source = {"label": "rule-based"}


def summary_source():
    """'AI-written, numbers verified' or 'rule-based' - shown under the summary on the dashboard."""
    return _source["label"]


def _has_key():
    return bool(os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("ANTHROPIC_API_KEY", "").strip())


def _post(url, headers, payload, tries=4):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"content-type": "application/json", **headers})
    for attempt in range(tries):               # 503 (busy) and 429 (rate limit) are temporary: wait and retry
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:400].replace("\n", " ")
            if e.code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                time.sleep(3 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code} from {url.split('?')[0].split('/')[2]}: {detail}") from None


_models_cache = {}


def _gemini_models(key):
    """Configured model first, then the other text 'flash' models this key can use (newest first)."""
    first = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    if "list" not in _models_cache:
        names = []
        try:
            req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
                                         headers={"x-goog-api-key": key})
            with urllib.request.urlopen(req, timeout=20) as r:
                for m in json.load(r).get("models", []):
                    n = m.get("name", "").split("/")[-1]
                    if ("generateContent" in m.get("supportedGenerationMethods", []) and "flash" in n
                            and not any(x in n for x in ("image", "tts", "audio", "live", "embed", "robot", "computer"))):
                        names.append(n)
        except Exception:
            pass
        names.sort(key=lambda n: ("lite" in n, [-ord(c) for c in n]))   # non-lite first, then newest name first
        _models_cache["list"] = names[:5]
    return [first] + [n for n in _models_cache["list"] if n != first]


def _call_llm(prompt):
    """Gemini (free tier, GEMINI_API_KEY) is used first; otherwise Claude (ANTHROPIC_API_KEY). Returns text or raises."""
    g = os.getenv("GEMINI_API_KEY", "").strip()
    if g:
        last = None
        for model in _gemini_models(g):          # configured model first, then other flash models
            try:
                out = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                            {"x-goog-api-key": g},
                            {"contents": [{"parts": [{"text": prompt}]}],
                             "generationConfig": {"temperature": 0.2, "maxOutputTokens": 4000}}, tries=2)
                cand = out["candidates"][0]
                text = "".join(p.get("text", "") for p in cand["content"]["parts"]).strip()
                if text and cand.get("finishReason", "STOP") == "STOP":
                    return text
                last = RuntimeError(f"Gemini output cut short ({cand.get('finishReason')}) on {model}")
            except RuntimeError as e:
                last = e
                if not any(c in str(e) for c in ("HTTP 503", "HTTP 404", "HTTP 429", "HTTP 500")):
                    raise                         # key problems (400/403) will not be fixed by another model
        raise last or RuntimeError("Gemini returned no text")
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise RuntimeError("no API key")
    out = _post("https://api.anthropic.com/v1/messages",
                {"x-api-key": key, "anthropic-version": "2023-06-01"},
                {"model": os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"), "max_tokens": 500,
                 "messages": [{"role": "user", "content": prompt}]})
    return out["content"][0]["text"].strip()


def _prompt(facts):
    return ("You write the executive summary for a retail analytics dashboard.\n"
            "Rules: use ONLY the facts below. Copy every number exactly as written (same digits, same units). "
            "Do not calculate new numbers, do not round, do not add numbers from anywhere else. "
            "5 to 7 sentences, plain English, for a manager. Mention that the data is simulated. "
            "Say what looks worrying and one sensible action. No headings, no bullet points.\n\nFACTS:\n" + facts)


def _complete(text):
    """A usable executive summary: several sentences, finished, and it says the data is simulated."""
    t = text.strip()
    return len(t) >= 250 and t[-1] in ".!?" and "simulat" in t.lower() and t.count(".") >= 4


_lock = threading.Lock()
_inflight = set()
_retry_after = {}                  # key -> time before which the AI is not asked again (after a failure)
RETRY_SECONDS = 600


def _read_cache(key):
    if key in _mem:
        return _mem[key]
    try:
        if CACHE.exists():
            c = json.loads(CACHE.read_text(encoding="utf-8"))
            if c.get("key") == key:
                _mem[key] = c["text"]
                return c["text"]
    except Exception:
        pass
    return None


def _write_cache(key, text):
    _mem[key] = text
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps({"key": key, "text": text}), encoding="utf-8")
    except Exception:
        pass


def _ai_worker(key, facts):
    """Runs in a background thread - a page request never waits for the AI."""
    try:
        allowed = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", facts)]
        for _ in range(2):         # one retry if the text does not check out
            try:
                text = _call_llm(_prompt(facts))
            except Exception as e:
                print(f"[summary] AI summary skipped ({type(e).__name__}: {e}); using rule-based text.")
                _retry_after[key] = time.time() + RETRY_SECONDS
                return
            bad = check_numbers(text, allowed)
            if bad:
                print(f"[summary] AI text rejected, numbers not in the data: {bad}")
                continue
            if not _complete(text):
                print("[summary] AI text rejected: too short, cut off, or does not say the data is simulated.")
                continue
            _write_cache(key, text)
            print("[summary] AI summary ready.")
            return
        _retry_after[key] = time.time() + RETRY_SECONDS
    finally:
        with _lock:
            _inflight.discard(key)


def generate_summary(k, seg, plat, cross_pct):
    """Returns at once. The rule-based text is shown until an AI text (written in the background, every number
    checked against the data) is ready; then the AI text is shown."""
    base = rule_based_summary(k, seg, plat, cross_pct)
    _source["label"] = "rule-based"
    if not _has_key():
        return base
    seg_lines = "; ".join(f"{r.segment}: {r.customers:,} customers, {r.customer_share_pct:.0f}% of customers, "
                          f"{r.revenue_share_pct:.0f}% of revenue" for r in seg.itertuples())
    facts = base + " Segments - " + seg_lines + "."
    key = hashlib.sha1(("v2|" + facts).encode()).hexdigest()   # v2: older cached texts are ignored
    text = _read_cache(key)
    if text:
        _source["label"] = "AI-written, numbers verified"
        return text
    with _lock:
        waiting = _retry_after.get(key, 0) > time.time()
        busy = key in _inflight
        if not busy and not waiting:
            _inflight.add(key)
            threading.Thread(target=_ai_worker, args=(key, facts), daemon=True).start()
            busy = True
    _source["label"] = ("rule-based (AI summary is being written, refresh in a minute)" if busy
                        else "rule-based (AI is busy right now, will retry later)")
    return base


def rule_based_summary(k, seg, plat, cross_pct):
    best = plat.sort_values("repeat_rate_pct", ascending=False).iloc[0]
    worst = plat.sort_values("repeat_rate_pct").iloc[0]
    loyal = seg[seg["segment"] == "Loyal High-Value"]
    parts = [
        f"As of {k['as_of']}, {k['customers']:,} customers placed {k['orders']:,} orders worth Rs. {k['revenue']:,.0f} "
        f"(average order Rs. {k['aov']:,.0f}). {k['repeat_rate_pct']:.0f}% of customers bought more than once, "
        f"and {cross_pct:.0f}% used more than one platform."
    ]
    if len(loyal):
        r = loyal.iloc[0]
        parts.append(f"Loyal High-Value customers are {r['customer_share_pct']:.0f}% of customers but "
                     f"{r['revenue_share_pct']:.0f}% of revenue.")
    parts.append(f"{k['discount_order_pct']:.0f}% of orders carried a discount (Rs. {k['discount_total']:,.0f} in total). "
                 f"{k['negative_clv_pct']:.0f}% of customers have a negative margin-adjusted CLV, "
                 f"meaning discounts cost more than they earned.")
    parts.append(f"{k['at_risk']:,} of {k['active_repeat']:,} active repeat customers ({k['at_risk_pct']:.0f}%) "
                 f"are at risk of churn.")
    parts.append(f"Repeat rate is highest on {best['platform_name']} ({best['repeat_rate_pct']:.0f}%) and lowest on "
                 f"{worst['platform_name']} ({worst['repeat_rate_pct']:.0f}%).")
    parts.append("Note: this data is simulated.")
    return " ".join(parts)


def check_numbers(text, allowed_numbers, tol=0.5):
    """Guardrail for an AI-written summary: every number in the text must match a known number."""
    found = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", text)]
    allowed = [float(a) for a in allowed_numbers]
    bad = [x for x in found if not any(abs(x - a) <= tol for a in allowed)]
    return bad
