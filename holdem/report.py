"""Build the Chinese markdown report from a run's hands.jsonl + meta.json."""
import json
import statistics
from .evaluator import hand_name


def _pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def compute_stats(hands, hero):
    hero = str(hero)
    st = {"hands": len(hands), "vpip": 0, "pfr": 0, "decisions": 0, "invalid": 0,
          "latencies": [], "errors": [], "wtsd": 0, "wsd": 0, "won_hands": 0,
          "tokens_in": 0, "tokens_out": 0, "actions": {}}
    for h in hands:
        acts = [a for a in h["actions"] if str(a["seat"]) == hero]
        pre = [a for a in acts if a["street"] == "preflop" and a["action"] not in ("small_blind", "big_blind")]
        if any(a["action"] in ("call", "raise") for a in pre):
            st["vpip"] += 1
        if any(a["action"] == "raise" for a in pre):
            st["pfr"] += 1
        for a in acts:
            if a["action"] in ("small_blind", "big_blind"):
                continue
            st["decisions"] += 1
            st["actions"][a["action"]] = st["actions"].get(a["action"], 0) + 1
            m = a.get("meta") or {}
            if not a.get("valid", True) or m.get("llm_valid") is False:
                st["invalid"] += 1
                st["errors"].append({"hand": h["hand_id"], "error": m.get("error", "invalid"),
                                     "raw": m.get("raw", "")[:200]})
            if "latency_s" in m:
                st["latencies"].append(m["latency_s"])
            u = m.get("usage") or {}
            st["tokens_in"] += u.get("prompt_tokens", u.get("input_tokens", 0)) or 0
            st["tokens_out"] += u.get("completion_tokens", u.get("output_tokens", 0)) or 0
        if hero in {str(k) for k in h.get("showdown_hands", {})}:
            st["wtsd"] += 1
            if h["winnings"].get(hero, h["winnings"].get(int(hero), 0)) > 0:
                st["wsd"] += 1
        if h["net"].get(hero, h["net"].get(int(hero) if hero.isdigit() else hero, 0)) > 0:
            st["won_hands"] += 1
    return st


def _g(d, k):
    return d.get(str(k), d.get(k))


def build_report(meta, hands):
    hero = meta["hero_seat"]
    bb = meta["big_blind"]
    st = compute_stats(hands, hero)
    start = meta["starting_stack"]
    end = meta["final_stacks"][str(hero)] if str(hero) in meta["final_stacks"] else meta["final_stacks"][hero]
    net = end - start
    n = st["hands"]
    bb100 = (net / bb) / n * 100 if n else 0
    lat = st["latencies"]
    L = []
    L.append(f"# 德州扑克模拟报告：{meta['hero_label']}\n")
    if meta.get("stand_in"):
        L.append(f"> ⚠️ **本次是替身（stand-in）运行，不是 Jev。** 决策模型：`{meta['backend']}`。"
                 "接入 Jev 的 API key 后，用 `--backend jev` 重跑即可得到 Jev 的真实结果。\n")
    L.append(f"- 运行时间：{meta['started_at']} → {meta['ended_at']}（Asia/Shanghai，UTC+8）")
    L.append(f"- 时间上限：{meta['time_limit_s']} 秒；实际用时 {meta['elapsed_s']:.0f} 秒；结束原因：{meta['stop_reason']}")
    L.append(f"- 牌桌：{meta['n_seats']} 人桌（6-max），盲注 ${meta['small_blind']}/${meta['big_blind']}，"
             f"所有人起始 ${start}（虚拟筹码）；对手破产自动补码，模型不补码")
    L.append(f"- 随机种子：{meta['seed']}（发牌与机器人可复现；LLM 输出本身不确定）")
    L.append(f"- 对手：" + "、".join(f"座位{s} {nm}" for s, nm in meta["opponents"].items()) + "\n")

    L.append("## 结果\n")
    L.append("| 指标 | 数值 |\n|---|---|")
    L.append(f"| 起始筹码 | ${start} |")
    L.append(f"| 结束筹码 | ${end} |")
    L.append(f"| **净输赢** | **{'+' if net >= 0 else '-'}${abs(net)}**（{net / bb:+.1f} BB） |")
    L.append(f"| 手数 | {n} |")
    L.append(f"| bb/100 | {bb100:+.1f} |")
    L.append(f"| VPIP / PFR | {_pct(st['vpip'], n)} / {_pct(st['pfr'], n)} |")
    L.append(f"| 摊牌率 (WTSD) / 摊牌胜率 | {_pct(st['wtsd'], n)} / {_pct(st['wsd'], st['wtsd'])} |")
    L.append(f"| 决策次数 | {st['decisions']} |")
    if lat:
        q = sorted(lat)
        p95 = q[min(len(q) - 1, int(0.95 * len(q)))]
        L.append(f"| 决策延迟 平均 / 中位 / P95 / 最大 | {statistics.mean(lat):.2f}s / "
                 f"{statistics.median(lat):.2f}s / {p95:.2f}s / {max(lat):.2f}s |")
    L.append(f"| 无效输出（回退为过牌/弃牌） | {st['invalid']} / {st['decisions']}（{_pct(st['invalid'], st['decisions'])}） |")
    if st["tokens_in"]:
        L.append(f"| Token 用量（输入/输出） | {st['tokens_in']:,} / {st['tokens_out']:,} |")
        if str(meta.get("backend", "")).startswith("jev"):
            L.append(f"| API 费用估算 | ≈ ${st['tokens_in'] * 0.042 / 1e6:.4f}（输入 $0.042/百万 token，输出免费） |")
    L.append(f"| 动作分布 | " + "，".join(f"{k} {v}" for k, v in sorted(st["actions"].items())) + " |\n")

    if meta.get("action_delay_s"):
        L.append(f"> **观战延迟：** 本次开启了实时观战页面，每个动作后人为暂停 {meta['action_delay_s']} 秒"
                 f"（每手结束暂停 {4 * meta['action_delay_s']:.1f} 秒）以便人眼跟上，因此 10 分钟内打的手数"
                 "明显少于不开观战时；这只影响手数，不影响决策。\n")
    L.append("> **方差提醒：** 10 分钟的 LLM 对局只能打几十到一两百手，德州扑克的标准差约为每 100 手 "
             "80–100 BB，这么小的样本里一两手大底池就能决定输赢。以上数字只是一次演示，"
             "**不能**据此判断模型的真实水平；要有统计意义通常需要数万手。\n")

    L.append("## 对手情况\n")
    L.append("| 座位 | 名称 | 结束筹码 | 补码次数 | 净输赢（含补码） |\n|---|---|---|---|---|")
    for s, nm in meta["opponents"].items():
        fs = meta["final_stacks"][str(s)]
        rb = meta["rebuys"].get(str(s), 0)
        L.append(f"| {s} | {nm} | ${fs} | {rb} | {fs - start - rb * start:+d} |")
    L.append("")

    involved = [h for h in hands if (_g(h["contributions"], hero) or 0) > bb]
    big = sorted(involved, key=lambda h: h["contested_pot"], reverse=True)[:5]
    L.append("## 模型参与的最大底池（Top 5，模型投入超过 1BB）\n")
    L.append("| 手号 | 底池 | 模型手牌 | 公共牌 | 牌型 | 模型净输赢 |\n|---|---|---|---|---|---|")
    for h in big:
        hole = _g(h["hole_cards"], hero) or []
        board = h["board"]
        hn = hand_name(hole + board) if len(board) >= 3 and hole else "-"
        L.append(f"| #{h['hand_id']} | ${h['contested_pot']} | {' '.join(hole)} | {' '.join(board) or '-'} | "
                 f"{hn}{'（摊牌）' if h['showdown'] else ''} | {_g(h['net'], hero):+d} |")
    L.append("")

    # stack trajectory
    L.append("## 筹码走势\n")
    L.append("```")
    traj = [start] + [_g(h["stacks_after"], hero) for h in hands]
    step = max(1, len(traj) // 25)
    lo, hi = min(traj), max(traj)
    for i in range(0, len(traj), step):
        v = traj[i]
        bar = int(40 * (v - lo) / (hi - lo)) if hi > lo else 20
        L.append(f"手{i:>4} ${v:>5} |{'█' * bar}")
    if (len(traj) - 1) % step:
        v = traj[-1]
        bar = int(40 * (v - lo) / (hi - lo)) if hi > lo else 20
        L.append(f"手{len(traj) - 1:>4} ${v:>5} |{'█' * bar}")
    L.append("```\n")

    if st["errors"]:
        L.append("## 无效输出样例\n")
        for e in st["errors"][:8]:
            L.append(f"- 手 #{e['hand']}：{e['error']}" + (f" — 原始输出 `{e['raw']}`" if e['raw'] else ""))
        L.append("")
    L.append("## 文件\n")
    L.append("- `hands.jsonl`：每手牌一行（所有底牌、公共牌、动作、模型原始输出与延迟、底池分配）")
    L.append("- `meta.json`：运行配置与最终筹码\n")
    return "\n".join(L), st


def comparison_section(meta, st, hands, other_dir):
    """Markdown section comparing this run with another run directory (e.g. the DeepSeek stand-in)."""
    import os
    try:
        om = json.load(open(os.path.join(other_dir, "meta.json")))
        oh = [json.loads(l) for l in open(os.path.join(other_dir, "hands.jsonl"))]
    except OSError as e:
        return f"## 与对照组比较\n\n无法读取 {other_dir}：{e}\n"
    ost = compute_stats(oh, om["hero_seat"])
    bb = meta["big_blind"]

    def row(m, s, hs):
        end = m["final_stacks"][str(m["hero_seat"])]
        net = end - m["starting_stack"]
        n = len(hs)
        lat = s["latencies"]
        rebuys = sum(v for k, v in m["rebuys"].items() if k != str(m["hero_seat"]))
        return [m["hero_label"], f"${m['starting_stack']} → ${end}", f"{net:+d}", str(n),
                f"{(net / bb) / n * 100:+.1f}" if n else "n/a", f"{_pct(s['vpip'], n)} / {_pct(s['pfr'], n)}",
                f"{statistics.mean(lat):.2f}s" if lat else "n/a", _pct(s["invalid"], s["decisions"]),
                str(rebuys), f"{m.get('action_delay_s', 0)}s"]

    L = ["## 与 DeepSeek 替身对照（同一种子、同一牌桌配置）\n",
         "| 模型 | 筹码 | 净输赢 | 手数 | bb/100 | VPIP/PFR | 平均延迟 | 无效率 | 对手补码次数 | 观战延迟 |",
         "|---|---|---|---|---|---|---|---|---|---|",
         "| " + " | ".join(row(meta, st, hands)) + " |",
         "| " + " | ".join(row(om, ost, oh)) + " |", "",
         "说明：",
         "- **种子相同但牌并不相同。** 发牌和机器人共用同一个随机数序列；只要两个模型在某一手做出不同动作"
         "（比如一个弃牌一个跟注），后面机器人的随机决策和之后每手的发牌就会分岔，所以这不是“同一副牌”的对照（不是 duplicate poker）。",
         "- **对手补码。** 随机跟注机器人和跟注站会不断输光并补码，等于持续往桌上送钱，赢多少很大程度取决于从它们身上拿到了多少。",
         "- **手数不同。** 两次运行的决策速度（以及是否开了观战延迟）不同，10 分钟内的手数不同；比较请看 bb/100 而非总输赢。方差问题见上文“方差提醒”。",
         "- **输入形式不同。** DeepSeek 收到 JSON 状态并自由输出动作和金额；Jev 只能在 7 个抽象选项（弃/过/跟/小中大加注/全下）里选一个，下注金额由代码按底池比例换算。", ""]
    return "\n".join(L)
