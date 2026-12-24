#!/usr/bin/env python3
"""Large duplicate-style comparison: Jev vs DeepSeek against the same bots on the same cards.

Design (see report for the rationale):
  * deal d uses a deck seeded by (seed, d) -> identical cards per absolute seat for both models
  * every deal is played 6 times ("rotations"): the model sits in seat r = 0..5, the 5 bots keep the
    same order relative to the model; so the model gets every seat's cards/position once per deal
  * every hand starts with all 6 players at $1000 (100 BB): equivalent to auto top-up for everyone,
    needed so hands are independent and the pairing works; bots are reseeded per (deal, rotation, seat)
  * hands run concurrently (thread pools), results append to JSONL (resumable checkpoints)
  * stops on: all deals done / wall-time limit / estimated API spend cap
"""
import argparse
import hashlib
import json
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from holdem.cards import Deck
from holdem.engine import Table
from holdem.players import TightAggressiveBot, LoosePassiveBot, RandomCallerBot
from holdem.llm import LLMPlayer, JevPlayer, DeepSeekBackend, JevBackend

# prices (USD per 1M tokens). DeepSeek deepseek-flash PEAK rates used as a conservative upper bound
# (off-peak is half). Source: https://api-docs.deepseek.com/quick_start/pricing (checked 2026-10-22)
PRICE = {
    "deepseek": {"hit": 0.006, "miss": 0.30, "out": 1.20},
    "jev": {"in": 0.042, "out": 0.0},  # https://docs.typesafe.ai/models
}
BOTS = [("TAG-1", TightAggressiveBot), ("跟注站-1", LoosePassiveBot), ("随机-1", RandomCallerBot),
        ("TAG-2", TightAggressiveBot), ("跟注站-2", LoosePassiveBot)]


def h32(*parts):
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def ds_peak(ts=None):
    """DeepSeek peak hours: 01:00-04:00 and 06:00-10:00 UTC, Mon-Fri (off-peak = half price)."""
    g = time.gmtime(ts if ts is not None else time.time())
    return g.tm_wday < 5 and (1 <= g.tm_hour < 4 or 6 <= g.tm_hour < 10)


def usage_cost(model, u, ts=None):
    if not u:
        return 0.0
    if model == "deepseek":
        p = PRICE["deepseek"]
        if not ds_peak(ts):
            p = {k: v / 2 for k, v in p.items()}
        hit = u.get("prompt_cache_hit_tokens", 0)
        miss = u.get("prompt_cache_miss_tokens", u.get("prompt_tokens", 0) - hit)
        return (hit * p["hit"] + miss * p["miss"] + u.get("completion_tokens", 0) * p["out"]) / 1e6
    return u.get("input_tokens", 0) * PRICE["jev"]["in"] / 1e6


def play_one(model, backend, seed, deal, rot):
    hero = JevPlayer(backend, name="Jev") if model == "jev" else LLMPlayer(backend, name="DeepSeek")
    lineup = [hero] + [cls(name, seed=h32(seed, deal, rot, name)) for name, cls in BOTS]
    players = [None] * 6
    for k, p in enumerate(lineup):
        players[(rot + k) % 6] = p
    button = deal % 6
    deck_seed = h32("deck", seed, deal)
    t = Table(players, 5, 10, 1000, rng=random.Random(0), rebuy_seats=[],
              deck_factory=lambda: Deck(random.Random(deck_seed)), button=button)
    rec = t.play_hand()
    hs = rot
    acts = []
    tin = tout = 0
    cost = 0.0
    lat = []
    invalid = 0
    for a in rec["actions"]:
        if a["seat"] != hs or a["action"] in ("small_blind", "big_blind"):
            continue
        m = a.get("meta") or {}
        u = m.get("usage") or {}
        cost += usage_cost(model, u)
        tin += u.get("prompt_tokens", u.get("input_tokens", 0)) or 0
        tout += u.get("completion_tokens", u.get("output_tokens", 0)) or 0
        if "latency_s" in m:
            lat.append(m["latency_s"])
        bad = (not a.get("valid", True)) or m.get("llm_valid") is False
        invalid += bad
        acts.append({k: a.get(k) for k in ("street", "action", "to", "amount")} |
                    {"valid": not bad, "lat": m.get("latency_s"), "err": m.get("error"),
                     "choice": m.get("choice"), "conf": m.get("confidence")})
    pre = [x for x in acts if x["street"] == "preflop"]
    return {
        "model": model, "deal": deal, "rot": rot, "hero_seat": hs, "button": button,
        "position": rec["positions"][hs], "hole": rec["hole_cards"][hs], "board": rec["board"],
        "net": rec["net"][hs], "vpip": any(x["action"] in ("call", "raise") for x in pre),
        "pfr": any(x["action"] == "raise" for x in pre), "showdown": hs in rec.get("showdown_hands", {}),
        "contested_pot": rec["contested_pot"], "decisions": len(acts), "invalid": invalid,
        "latencies": lat, "tokens_in": tin, "tokens_out": tout, "cost": cost, "actions": acts,
        "bots_net": {rec["names"][s]: rec["net"][s] for s in range(6) if s != hs},
        "ts": time.time(), "price_period": ("peak" if ds_peak() else "off-peak") if model == "deepseek" else "flat",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="runs/compare-big")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--deals", type=int, default=1667, help="each deal = 6 hands per model")
    ap.add_argument("--hours", type=float, default=2.5)
    ap.add_argument("--budget", type=float, default=4.6, help="USD cap on estimated spend (both models)")
    ap.add_argument("--ds-workers", type=int, default=24)
    ap.add_argument("--jev-workers", type=int, default=8)
    ap.add_argument("--models", default="jev,deepseek")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    models = args.models.split(",")
    backends = {}
    if "jev" in models:
        backends["jev"] = JevBackend(timeout=30)
    if "deepseek" in models:
        backends["deepseek"] = DeepSeekBackend(timeout=60)

    lock = threading.Lock()
    stop = threading.Event()
    deadline = time.time() + args.hours * 3600
    state = {m: {"done": 0, "cost": 0.0, "errors": 0} for m in models}
    files = {}
    done_keys = {m: set() for m in models}
    for m in models:
        path = os.path.join(args.out, f"hands_{m}.jsonl")
        if os.path.exists(path):  # resume from checkpoint
            for line in open(path):
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                done_keys[m].add((r["deal"], r["rot"]))
                state[m]["done"] += 1
                c = r["cost"]
                if m == "deepseek" and "ts" not in r:
                    c /= 2  # phase-1 records were priced at peak but ran 08:41-08:48 Beijing (off-peak)
                state[m]["cost"] += c
        files[m] = open(path, "a")
    t0 = time.time()

    def write_progress(reason=None):
        prog = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "elapsed_s": round(time.time() - t0),
                "target_deals": args.deals, "budget_usd": args.budget,
                "spend_usd_est": round(sum(s["cost"] for s in state.values()), 4),
                "models": state, "stopped": reason}
        with open(os.path.join(args.out, "progress.json"), "w") as f:
            json.dump(prog, f, ensure_ascii=False, indent=1)

    def task(m, deal, rot):
        if stop.is_set():
            return
        if time.time() > deadline:
            stop.set()
            return
        try:
            r = play_one(m, backends[m], args.seed, deal, rot)
        except Exception as e:  # engine error: record and continue
            with lock:
                state[m]["errors"] += 1
            print(f"[{m}] deal {deal} rot {rot} error {e!r}"[:300], flush=True)
            return
        with lock:
            files[m].write(json.dumps(r, ensure_ascii=False) + "\n")
            files[m].flush()
            state[m]["done"] += 1
            state[m]["cost"] += r["cost"]
            total = sum(s["cost"] for s in state.values())
            if total >= args.budget:
                stop.set()
            if state[m]["done"] % 100 == 0:
                write_progress()
                print(f"[{time.time() - t0:7.0f}s] {m}: {state[m]['done']} hands, "
                      f"spend ${total:.3f}", flush=True)

    pools = {m: ThreadPoolExecutor(max_workers=(args.jev_workers if m == "jev" else args.ds_workers))
             for m in models}
    for deal in range(args.deals):  # FIFO order: both models advance deal by deal
        for m in models:
            for rot in range(6):
                if (deal, rot) not in done_keys[m]:
                    pools[m].submit(task, m, deal, rot)
    for p in pools.values():
        p.shutdown(wait=True)
    reason = "budget" if sum(s["cost"] for s in state.values()) >= args.budget else (
        "time" if time.time() > deadline else "all deals done")
    write_progress(reason)
    print("finished:", reason, json.dumps(state), flush=True)


if __name__ == "__main__":
    main()
