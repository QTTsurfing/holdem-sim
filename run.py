#!/usr/bin/env python3
"""Run a timed NLHE session: one model player vs 5 rule-based bots.

Examples:
  python run.py --backend deepseek --seconds 600 --seed 42      # stand-in (not Jev)
  python run.py --backend jev --seconds 600                      # needs JEV_API_KEY (see README)
  python run.py --backend openai --seconds 600                   # any OpenAI-compatible chat model
  python run.py --backend bot --seconds 30                       # offline smoke test (TAG bot as hero)
"""
import argparse
import datetime as dt
import json
import os
import random
import sys
import time

from holdem.engine import Table
from holdem.players import TightAggressiveBot, LoosePassiveBot, RandomCallerBot
from holdem.llm import LLMPlayer, JevPlayer, DeepSeekBackend, OpenAICompatBackend, JevBackend
from holdem.report import build_report, comparison_section
from holdem.viewer import Viewer, build_snapshot
from holdem.companion import serve_companion


def make_hero(backend):
    if backend == "deepseek":
        b = DeepSeekBackend()
        return LLMPlayer(b, name="DeepSeek(替身)"), b.label, True
    if backend == "openai":
        b = OpenAICompatBackend()
        return LLMPlayer(b, name=os.environ.get("LLM_NAME", b.model)), b.label, False
    if backend == "jev":
        b = JevBackend()
        return JevPlayer(b, name="Jev"), b.label, False
    if backend == "bot":
        return TightAggressiveBot("HeroTAG", seed=999), "rule-based TAG (smoke test)", True
    raise SystemExit(f"unknown backend {backend}")


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="deepseek", choices=["deepseek", "openai", "jev", "bot"])
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--max-hands", type=int, default=100000)
    ap.add_argument("--stack", type=int, default=1000)
    ap.add_argument("--sb", type=int, default=5)
    ap.add_argument("--bb", type=int, default=10)
    ap.add_argument("--out", default=None)
    ap.add_argument("--viewer", action="store_true", help="serve a live table at http://HOST:PORT")
    ap.add_argument("--companion", action="store_true",
                    help="serve the mobile-first offline rational decision companion (docs/)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--action-delay", type=float, default=None,
                    help="seconds to pause after each action (default 0.6 with --viewer, else 0)")
    ap.add_argument("--viewer-linger", type=float, default=900,
                    help="keep the viewer up this many seconds after the game ends")
    ap.add_argument("--compare", default=None, help="another run dir to compare against in the report")
    args = ap.parse_args()

    if args.companion:
        serve_companion(args.host, args.port)
        return

    hero, label, stand_in = make_hero(args.backend)
    opps = [TightAggressiveBot("TAG-1", seed=args.seed + 1), LoosePassiveBot("跟注站-1", seed=args.seed + 2),
            RandomCallerBot("随机-1", seed=args.seed + 3), TightAggressiveBot("TAG-2", seed=args.seed + 4),
            LoosePassiveBot("跟注站-2", seed=args.seed + 5)]
    players = [hero] + opps
    table = Table(players, args.sb, args.bb, args.stack, rng=random.Random(args.seed), hero_seat=0)

    delay = args.action_delay if args.action_delay is not None else (0.6 if args.viewer else 0.0)
    viewer = None
    t0 = time.time()
    log, decisions = [], []
    if args.viewer:
        viewer = Viewer(args.host, args.port).start()
        print(f"Live viewer: {viewer.url}", flush=True)

        def on_event(kind, tbl, info):
            if kind == "action":
                e = info["entry"]
                txt = {"fold": "弃牌", "check": "过牌", "call": "跟注", "raise": "加注到"}.get(e["action"], e["action"])
                if e["action"] == "raise":
                    txt += f" ${e['to']}" + ("（全下）" if e.get("all_in") else "")
                elif e["action"] == "call":
                    txt += f" ${e.get('amount', 0)}" + ("（全下）" if tbl.seats[e["seat"]].stack == 0 else "")
                if not e.get("valid", True):
                    txt += " ⚠无效输出回退"
                log.append({"hand": tbl.current_hand_id, "seat": e["seat"], "text": txt,
                            "text_full": f"{e['name']}（{e['street']}）{txt}"})
                m = e.get("meta")
                if e["seat"] == 0 and m is not None:
                    hero_s = tbl.seats[0]
                    decisions.append({"hand": tbl.current_hand_id, "street": e["street"],
                                      "cards": " ".join(hero_s.hole), "board": " ".join(tbl.board),
                                      "result": txt, "choice": m.get("choice"),
                                      "probabilities": m.get("probabilities") or {},
                                      "confidence": m.get("confidence"), "latency": m.get("latency_s"),
                                      "error": m.get("error")})
            elif kind == "hand_start":
                for a in tbl.history:
                    log.append({"hand": tbl.current_hand_id, "seat": a["seat"],
                                "text": ("小盲" if a["action"] == "small_blind" else "大盲") + f" ${a['amount']}",
                                "text_full": f"{a['name']} 下{'小' if a['action'] == 'small_blind' else '大'}盲 ${a['amount']}"})
            elif kind == "street":
                log.append({"hand": tbl.current_hand_id, "seat": -1, "text": "",
                            "text_full": f"—— {info['street']}：{' '.join(tbl.board)}"})
            elif kind == "hand_end":
                rec = info["record"]
                w = "，".join(f"{rec['names'][s]} 赢 ${a}" for s, a in rec["winnings"].items())
                log.append({"hand": tbl.current_hand_id, "seat": -1, "text": "", "text_full": f"结算：{w}"})
            viewer.publish(build_snapshot(tbl, kind, info, 0, time.time() - t0, args.stack, decisions, log,
                                          args.seconds))
            if delay and kind in ("action", "street"):
                time.sleep(delay)
            elif delay and kind == "hand_end":
                time.sleep(delay * 4)

        table.on_event = on_event

    out = args.out or os.path.join("runs", dt.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{args.backend}")
    os.makedirs(out, exist_ok=True)
    started = now()
    t0 = time.time()
    hands = []
    stop = "time limit"
    with open(os.path.join(out, "hands.jsonl"), "w") as f:
        while True:
            if time.time() - t0 >= args.seconds:
                stop = "达到时间上限（当前手打完后停止）"
                break
            if len(hands) >= args.max_hands:
                stop = "达到最大手数"
                break
            if table.seats[0].stack == 0:
                stop = "模型筹码输光"
                break
            rec = table.play_hand()
            if rec is None:
                stop = "人数不足"
                break
            rec["elapsed_s"] = round(time.time() - t0, 2)
            hands.append(json.loads(json.dumps(rec)))  # normalise keys to str
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            h0 = rec["stacks_after"][0]
            print(f"[{rec['elapsed_s']:7.1f}s] hand {rec['hand_id']:4d}  hero {rec['net'][0]:+5d}  stack ${h0}",
                  flush=True)
    meta = {
        "hero_seat": 0, "hero_label": hero.name, "backend": label, "stand_in": stand_in,
        "seed": args.seed, "time_limit_s": args.seconds, "elapsed_s": time.time() - t0,
        "started_at": started, "ended_at": now(), "stop_reason": stop,
        "n_seats": len(players), "small_blind": args.sb, "big_blind": args.bb,
        "starting_stack": args.stack,
        "opponents": {str(i): p.name for i, p in enumerate(players) if i != 0},
        "final_stacks": {str(s.idx): s.stack for s in table.seats},
        "rebuys": {str(s.idx): s.rebuys for s in table.seats},
        "action_delay_s": delay, "viewer": bool(args.viewer),
    }
    with open(os.path.join(out, "meta.json"), "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    md, st = build_report(meta, hands)
    if args.compare and "## 与 DeepSeek 替身对照" not in md:  # append exactly once
        md += "\n" + comparison_section(meta, st, hands, args.compare)
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write(md)
    print(md)
    print(f"\nReport: {os.path.abspath(os.path.join(out, 'report.md'))}", flush=True)
    if viewer:
        viewer.publish({**build_snapshot(table, "end", {}, 0, meta["elapsed_s"], args.stack, decisions, log,
                                         args.seconds), "status": "finished"})
        print(f"Viewer stays up for {args.viewer_linger:.0f}s at {viewer.url}", flush=True)
        time.sleep(args.viewer_linger)


if __name__ == "__main__":
    main()
