"""LLM / decision-model players.

LLMPlayer  : chat-style model that must reply with a JSON action. Backends:
             - OpenAICompatBackend (any /chat/completions endpoint: env LLM_BASE_URL, LLM_MODEL, LLM_API_KEY)
             - DeepSeekBackend      (stand-in, env DEEPSEEK_API_KEY)
JevPlayer  : TypeSafe Jev "System One" decision model. Jev does NOT generate text and is NOT
             OpenAI-chat-compatible; it answers typed questions (Choice/Noul/Score) via
             POST {base}/v1/systemone (TypeSafe) or compatible /decisions endpoints
             (OpenRouter, Venice ...). We ask one Choice question over abstract actions and
             code maps the choice to a concrete legal amount.
"""
import json
import os
import re
import time
import urllib.request
import urllib.error

from .players import Player


def _post_json(url, body, headers, timeout, retries=3):
    """POST JSON; retries 429/5xx with backoff (honours retry-after). Never logs headers/keys."""
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                try:
                    wait = float(e.headers.get("retry-after") or 0)
                except ValueError:
                    wait = 0
                time.sleep(max(wait, 0.5 * 2 ** attempt))
                continue
            raise RuntimeError(f"HTTP {e.code}: {detail}") from None


# ---------------------------------------------------------------------------- chat backends
class OpenAICompatBackend:
    """Minimal OpenAI-compatible /chat/completions client."""

    def __init__(self, base_url=None, model=None, api_key=None, timeout=60, json_mode=True,
                 extra_body=None, label=None):
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL", "")).rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL", "")
        self.api_key = api_key if api_key is not None else os.environ.get("LLM_API_KEY", "")
        if not self.base_url or not self.model:
            raise ValueError("OpenAI-compatible backend needs LLM_BASE_URL and LLM_MODEL")
        self.timeout = timeout
        self.json_mode = json_mode
        self.extra_body = extra_body or {}
        if not extra_body and os.environ.get("LLM_EXTRA_BODY"):
            self.extra_body = json.loads(os.environ["LLM_EXTRA_BODY"])
        self.label = label or f"openai-compat:{self.model}"

    def chat(self, messages, temperature=0.3, max_tokens=300):
        body = {"model": self.model, "messages": messages, "temperature": temperature,
                "max_tokens": max_tokens, **self.extra_body}
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        url = self.base_url + ("/chat/completions" if not self.base_url.endswith("/chat/completions") else "")
        data = _post_json(url, body, headers, self.timeout)
        text = data["choices"][0]["message"].get("content") or ""
        return text, data.get("usage", {})


class DeepSeekBackend(OpenAICompatBackend):
    """Stand-in backend (NOT Jev). Uses DEEPSEEK_API_KEY; model via DEEPSEEK_MODEL (default deepseek-flash)."""

    def __init__(self, model=None, timeout=60):
        key = os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            raise ValueError("DEEPSEEK_API_KEY not set")
        model = model or os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
        super().__init__(base_url="https://api.deepseek.com", model=model, api_key=key, timeout=timeout,
                         json_mode=True, extra_body={"thinking": {"type": "disabled"}},
                         label=f"deepseek:{model} (stand-in, not Jev)")


SYSTEM_PROMPT = """You are an expert No-Limit Texas Hold'em player at a 6-max cash table (play money).
Your goal is to maximise your chip winnings. Each turn you receive the game state as JSON.
Cards are 2 chars: rank 23456789TJQKA + suit s/h/d/c. Amounts are in dollars.
"raise" amount = the TOTAL you will have committed on THIS street after raising (a "raise to"
amount, also used for opening bets), and must be between legal_actions.raise.min_to and max_to.
Reply with ONLY a JSON object, no other text:
{"action": "fold" | "check" | "call" | "raise" | "allin", "amount": <int, only for raise>}
Only choose an action that is legal: check only if legal_actions.check is true; call only if
legal_actions.call is not null; raise only if legal_actions.raise is not null."""


def _compact_state(state):
    me = state["seat"]
    return {
        "you": {"seat": me, "position": state["position"], "hole_cards": state["hole_cards"],
                "stack": state["my_stack"], "committed_this_street": state["my_street_commit"]},
        "street": state["street"], "board": state["board"],
        "blinds": [state["small_blind"], state["big_blind"]],
        "pot_total": state["pot"], "current_bet_to_match": state["current_bet"],
        "to_call": state["to_call"],
        "players": [{k: p[k] for k in ("seat", "position", "stack", "street_commit", "status")}
                    for p in state["players"]],
        "action_history_this_hand": [
            {k: h[k] for k in ("street", "seat", "action", "amount", "to") if k in h}
            for h in state["history"]],
        "legal_actions": state["legal_actions"],
    }


def parse_action_json(text):
    """Extract the first JSON object from model output. Returns dict or None."""
    if not text:
        return None
    text = text.strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*?\}", text, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def check_legal(action, legal):
    """True if the parsed action is directly legal (no silent repair)."""
    if not isinstance(action, dict):
        return False
    a = str(action.get("action", "")).lower()
    if a == "fold":
        return bool(legal["fold"])
    if a == "check":
        return bool(legal["check"])
    if a == "call":
        return legal["call"] is not None
    if a in ("allin", "all_in", "all-in"):
        return legal["raise"] is not None or legal["call"] is not None
    if a in ("raise", "bet"):
        r = legal["raise"]
        if not r:
            return False
        try:
            amt = float(action.get("amount"))
        except (TypeError, ValueError):
            return False
        return r["min_to"] <= amt <= r["max_to"]
    return False


class LLMPlayer(Player):
    is_llm = True

    def __init__(self, backend, name="LLM", temperature=0.3):
        super().__init__(name)
        self.backend = backend
        self.temperature = temperature

    def act(self, state):
        msgs = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(_compact_state(state), ensure_ascii=False, separators=(",", ":"))}]
        t0 = time.time()
        meta = {"backend": self.backend.label}
        try:
            text, usage = self.backend.chat(msgs, temperature=self.temperature)
            meta.update({"raw": text[:500], "usage": usage})
        except Exception as e:
            meta.update({"latency_s": round(time.time() - t0, 3), "error": f"backend: {e}"[:300],
                         "llm_valid": False})
            self.last_meta = meta
            return None
        meta["latency_s"] = round(time.time() - t0, 3)
        action = parse_action_json(text)
        if action is None:
            meta.update({"error": "unparseable output", "llm_valid": False})
            self.last_meta = meta
            return None
        ok = check_legal(action, state["legal_actions"])
        meta["llm_valid"] = ok
        if not ok:
            meta["error"] = f"illegal action: {action}"
            self.last_meta = meta
            return None  # engine falls back to check/fold
        self.last_meta = meta
        return action


# ---------------------------------------------------------------------------- Jev decision model
class JevBackend:
    """TypeSafe System One / Decisions API client.

    Env: JEV_API_KEY (or TYPESAFE_API_KEY / OPENROUTER_API_KEY), JEV_BASE_URL, JEV_MODEL.
      TypeSafe direct : JEV_BASE_URL=https://api.typesafe.ai/v1/systemone   JEV_MODEL=jev-latest
      OpenRouter      : JEV_BASE_URL=https://openrouter.ai/api/alpha/decisions JEV_MODEL=typesafe/jev-1.14
      Venice          : JEV_BASE_URL=https://api.venice.ai/api/v1/decisions   JEV_MODEL=jev-latest
    """

    def __init__(self, base_url=None, model=None, api_key=None, timeout=30):
        self.url = base_url or os.environ.get("JEV_BASE_URL", "https://api.typesafe.ai/v1/systemone")
        self.model = model or os.environ.get("JEV_MODEL", "jev-latest")
        self.api_key = api_key or os.environ.get("JEV_API_KEY") or os.environ.get("TYPESAFE_API_KEY") \
            or os.environ.get("OPENROUTER_API_KEY")
        if not self.api_key:
            raise ValueError("Jev needs JEV_API_KEY (or TYPESAFE_API_KEY / OPENROUTER_API_KEY)")
        self.timeout = timeout
        self.label = f"jev:{self.model}"

    def decide(self, state, questions):
        body = {"model": self.model, "state": state, "questions": questions}
        return _post_json(self.url, body, {"Authorization": f"Bearer {self.api_key}"}, self.timeout)


JEV_OPTIONS = {
    "fold": "Fold the hand and give up the pot.",
    "check": "Check: put in no more chips (only possible when nothing is owed).",
    "call": "Call: match the current bet.",
    "raise_small": "Raise/bet small: about one third of the pot (or the minimum raise).",
    "raise_medium": "Raise/bet medium: about two thirds of the pot.",
    "raise_large": "Raise/bet large: about the size of the pot.",
    "all_in": "Go all-in with the whole stack.",
}


def jev_option_amount(option, state):
    """Map an abstract Jev choice to a concrete legal action (sizing math done in code)."""
    la = state["legal_actions"]
    pot, cb, to_call = state["pot"], state["current_bet"], state["to_call"]
    if option == "fold":
        return {"action": "fold"} if la["fold"] else {"action": "check"}
    if option == "check":
        return {"action": "check"} if la["check"] else None
    if option == "call":
        return {"action": "call"} if la["call"] is not None else None
    if option == "all_in":
        return {"action": "allin"}
    frac = {"raise_small": 1 / 3, "raise_medium": 2 / 3, "raise_large": 1.0}.get(option)
    if frac is None or not la["raise"]:
        return None
    r = la["raise"]
    target = cb + int(frac * (pot + to_call))  # "raise to": match the bet, then add frac x pot-after-call
    return {"action": "raise", "amount": max(r["min_to"], min(r["max_to"], target))}


class JevPlayer(Player):
    is_llm = True

    def __init__(self, backend, name="Jev"):
        super().__init__(name)
        self.backend = backend

    def legal_options(self, state):
        la = state["legal_actions"]
        opts = []
        if la["fold"]:
            opts.append("fold")
        if la["check"]:
            opts.append("check")
        if la["call"] is not None:
            opts.append("call")
        if la["raise"]:
            opts += ["raise_small", "raise_medium", "raise_large"]
        if la["raise"] or la["call"] is not None:
            opts.append("all_in")
        return opts

    def act(self, state):
        opts = self.legal_options(state)
        question = {"action": {
            "type": "choice",
            "instructions": ("You are the player described in `you`, playing No-Limit Texas Hold'em "
                             "to maximise chip winnings. Which action is the best play right now?"),
            "criteria": {o: JEV_OPTIONS[o] for o in opts}}}
        t0 = time.time()
        meta = {"backend": self.backend.label}
        try:
            resp = self.backend.decide(_compact_state(state), question)
        except Exception as e:
            meta.update({"latency_s": round(time.time() - t0, 3), "error": f"backend: {e}"[:300],
                         "llm_valid": False})
            self.last_meta = meta
            return None
        meta["latency_s"] = round(time.time() - t0, 3)
        ans = (resp.get("answers") or {}).get("action") or {}
        choice = ans.get("choice")
        meta.update({"raw": json.dumps(ans)[:500], "usage": resp.get("usage", {}),
                     "model_version": resp.get("model"), "choice": choice,
                     "probabilities": ans.get("probabilities"), "confidence": ans.get("confidence")})
        action = jev_option_amount(choice, state) if choice in opts else None
        meta["llm_valid"] = action is not None
        if action is None:
            meta["error"] = f"invalid choice: {choice!r}"
        self.last_meta = meta
        return action
