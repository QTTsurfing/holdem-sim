#!/usr/bin/env python3
"""Analyse runs/compare-big -> report.md (Chinese)."""
import json
import math
import os
import statistics as S
import sys
from collections import Counter, defaultdict

BB = 10
NAMES = {"jev": "Jev（TypeSafe jev-latest → jev-1.13.0）", "deepseek": "DeepSeek（deepseek-flash，非思考模式）"}


def load(path):
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r["model"] == "deepseek" and "ts" not in r:
            r["cost"] /= 2  # phase 1 (08:41-08:48 Beijing) was DeepSeek off-peak; stored cost assumed peak
        out[(r["deal"], r["rot"])] = r
    return out


def ci(xs):
    """mean and 95% half-width of a list."""
    n = len(xs)
    m = S.mean(xs)
    sd = S.stdev(xs) if n > 1 else float("nan")
    return m, 1.96 * sd / math.sqrt(n), sd


def fmt_ci(m, h, scale=1.0):
    return f"{m * scale:+.1f}（95% CI {(m - h) * scale:+.1f} ~ {(m + h) * scale:+.1f}）"


def main(d="runs/compare-big"):
    data = {m: load(os.path.join(d, f"hands_{m}.jsonl")) for m in ("jev", "deepseek")}
    prog = json.load(open(os.path.join(d, "progress.json"))) if os.path.exists(os.path.join(d, "progress.json")) else {}
    deals = sorted({k[0] for k in data["jev"]} & {k[0] for k in data["deepseek"]})
    deals = [x for x in deals if all((x, r) in data["jev"] and (x, r) in data["deepseek"] for r in range(6))]
    n_deals = len(deals)
    L = []
    L.append("# Jev vs DeepSeek：大样本对照（duplicate 发牌 + 座位轮换）\n")
    L.append("- 运行时间：2026-10-22 08:41–08:48（第一段，1000 副牌）+ 08:49–08:54（第二段续跑到 1667 副牌），共约 13 分钟（Asia/Shanghai，UTC+8）；"
             "限制：总时长 ≤3 小时、总费用 ≤$5，均未触及")
    L.append(f"- 报告生成：{prog.get('updated', '-')}；"
             f"停止原因：{ {'all deals done': '全部牌局完成', 'budget': '达到预算上限', 'time': '达到时间上限', None: '运行中/未知'}.get(prog.get('stopped'), prog.get('stopped'))}")
    L.append(f"- 纳入统计：**{n_deals} 副牌 × 6 个座位轮换 = 每个模型 {n_deals * 6} 手**（只统计两个模型都完整打完的牌局，保证一一配对）")
    extra = {m: len(data[m]) - n_deals * 6 for m in data}
    if any(extra.values()):
        L.append(f"- 未配对而未纳入的手数：Jev {extra['jev']}，DeepSeek {extra['deepseek']}")
    L.append("")
    L.append("## 实验设计\n")
    L.append("- 6 人桌，盲注 $5/$10；模型对 5 个规则机器人：TAG×2、跟注站×2、随机跟注×1（与之前 10 分钟对局相同）。")
    L.append("- **同一副牌：** 第 d 副牌的洗牌只由 (种子, d) 决定，每个座位拿到的底牌和 5 张公共牌对两个模型完全一样，与谁怎么打无关。")
    L.append("- **座位轮换：** 每副牌打 6 次，模型依次坐 6 个座位（机器人相对模型的顺序不变），所以每个模型都拿过这副牌里每一手底牌、每一个位置，抓牌运气在同一副牌内基本抵消。")
    L.append("- **筹码：** 每手开始时所有人（模型和机器人）都是 $1000（100 BB），相当于每手都自动补满。这样每手相互独立、配对才成立；"
             "和之前“模型不补码”的 10 分钟规则不同，但对两个模型完全一样。")
    L.append("- 机器人的随机数按 (种子, 牌局, 轮换, 机器人) 重置；只要两个模型在某手前几步动作相同，机器人的反应也完全相同。一旦模型动作不同，后续局面自然不同（这正是要比较的部分）。")
    L.append("- 两个模型收到完全相同的 JSON 局面；DeepSeek 自由输出动作和金额，Jev 只在合法的抽象选项（弃/过/跟/小·中·大加注/全下）中选一个，金额由代码按底池比例换算。")
    L.append("- 无观战、无动作延迟；并发调用 API（DeepSeek 32 线程、Jev 8 线程）。\n")

    rows = {}
    per_deal = {}
    for m in ("jev", "deepseek"):
        hs = [data[m][(x, r)] for x in deals for r in range(6)]
        xs = [sum(data[m][(x, r)]["net"] for r in range(6)) / BB for x in deals]  # bb per deal (6 hands)
        per_deal[m] = xs
        mh, hh, sdh = ci([h["net"] / BB for h in hs])
        md, hd, sdd = ci(xs)
        lat = [l for h in hs for l in h["latencies"]]
        dec = sum(h["decisions"] for h in hs)
        inv = sum(h["invalid"] for h in hs)
        q = sorted(lat)
        rows[m] = {
            "hands": len(hs), "net": sum(h["net"] for h in hs),
            "bb100": md / 6 * 100, "bb100_h": hd / 6 * 100, "bb100_naive_h": hh * 100, "sd_hand": sdh,
            "vpip": sum(h["vpip"] for h in hs) / len(hs), "pfr": sum(h["pfr"] for h in hs) / len(hs),
            "wtsd": sum(h["showdown"] for h in hs) / len(hs),
            "dec": dec, "inv": inv, "lat": S.mean(lat) if lat else float("nan"),
            "p95": q[int(0.95 * (len(q) - 1))] if q else float("nan"),
            "tin": sum(h["tokens_in"] for h in hs), "tout": sum(h["tokens_out"] for h in hs),
            "cost": sum(h["cost"] for h in hs), "hs": hs,
        }
    allcost = {m: sum(r["cost"] for r in data[m].values()) for m in data}

    L.append("## 每个模型的结果\n")
    L.append("| 指标 | Jev | DeepSeek |\n|---|---|---|")
    J, D = rows["jev"], rows["deepseek"]
    def line(label, f):
        L.append(f"| {label} | {f(J)} | {f(D)} |")
    line("手数", lambda r: f"{r['hands']:,}")
    line("净输赢（每手 $1000 起，累计）", lambda r: f"{'+' if r['net'] >= 0 else '-'}${abs(r['net']):,}")
    line("**bb/100（95% 置信区间）**", lambda r: f"**{r['bb100']:+.1f}**（{r['bb100'] - r['bb100_h']:+.1f} ~ {r['bb100'] + r['bb100_h']:+.1f}）")
    line("（参考）不利用轮换抵消运气时的 CI 半宽", lambda r: f"±{r['bb100_naive_h']:.1f}")
    line("VPIP / PFR", lambda r: f"{100 * r['vpip']:.1f}% / {100 * r['pfr']:.1f}%")
    line("摊牌率", lambda r: f"{100 * r['wtsd']:.1f}%")
    line("决策次数 / 无效决策", lambda r: f"{r['dec']:,} / {r['inv']}（{100 * r['inv'] / max(1, r['dec']):.2f}%）")
    line("平均延迟 / P95", lambda r: f"{r['lat']:.2f}s / {r['p95']:.2f}s")
    line("输入 / 输出 tokens", lambda r: f"{r['tin']:,} / {r['tout']:,}")
    line("API 费用（估算，见下注）", lambda r: f"${r['cost']:.3f}")
    L.append("")
    periods = Counter(r.get("price_period", "off-peak") for r in data["deepseek"].values())
    L.append(f"费用说明：按各家公布单价和接口返回的 usage 逐手计算。Jev：输入 $0.042/百万 token，输出免费。DeepSeek deepseek-flash："
             f"高峰价（UTC 01–04、06–10 点，工作日）缓存未命中 $0.30/M、命中 $0.006/M、输出 $1.20/M，其余时段半价；"
             f"本次 DeepSeek 手数按时段：" + "，".join(f"{k} {v}" for k, v in periods.items()) + "。"
             f"含未配对手在内，本次总花费估算 Jev ${allcost['jev']:.3f} + DeepSeek ${allcost['deepseek']:.3f} = **${sum(allcost.values()):.2f}**。"
             f"以 DeepSeek 控制台账单为准。\n")

    diffs = [a - b for a, b in zip(per_deal["jev"], per_deal["deepseek"])]
    md_, hd_, sd_ = ci(diffs)
    dm, dh = md_ / 6 * 100, hd_ / 6 * 100
    t = md_ / (sd_ / math.sqrt(len(diffs))) if sd_ > 0 else float("inf")
    sig = (dm - dh > 0) or (dm + dh < 0)
    L.append("## 配对差值：Jev 减 DeepSeek\n")
    L.append(f"- **差值 = {dm:+.1f} bb/100（95% CI {dm - dh:+.1f} ~ {dm + dh:+.1f}）**，t ≈ {t:.2f}，n = {len(diffs)} 副牌（每副 6 手）。")
    naive_h = 1.96 * math.sqrt(J['sd_hand'] ** 2 / J['hands'] + D['sd_hand'] ** 2 / D['hands']) * 100
    L.append(f"- 若当作两组独立样本（不配对），差值的 CI 半宽约 ±{naive_h:.1f} bb/100；配对后为 ±{dh:.1f}，同牌配对 + 轮换把噪声降低了约 {100 * (1 - dh / naive_h):.0f}%。")
    better = "Jev" if dm > 0 else "DeepSeek"
    if sig:
        L.append(f"- **结论：差异在统计上显著**（95% 置信区间不含 0）：在这套对手和设置下，{better} 赢得更多。")
    else:
        L.append(f"- **结论：差异在统计上不显著**（95% 置信区间包含 0）。点估计偏向 {better}，但这个样本量下不能排除两者其实一样，甚至相反。")
    same = sum(1 for x in deals for r in range(6) if data["jev"][(x, r)]["net"] == data["deepseek"][(x, r)]["net"])
    L.append(f"- 两个模型同一手结果完全相同的比例：{100 * same / (6 * n_deals):.1f}%（多为双方都早早弃牌的手）。\n")

    L.append("## 分位置 bb/100\n")
    L.append("| 位置 | Jev | DeepSeek |\n|---|---|---|")
    for pos in ["UTG", "HJ", "CO", "BTN", "SB", "BB"]:
        v = {}
        for m in ("jev", "deepseek"):
            xs = [h["net"] / BB for h in rows[m]["hs"] if h["position"] == pos]
            v[m] = f"{100 * S.mean(xs):+.1f}（{len(xs)} 手）" if xs else "-"
        L.append(f"| {pos} | {v['jev']} | {v['deepseek']} |")
    L.append("")

    L.append("## 钱从谁那里来（机器人的累计输赢，$）\n")
    L.append("| 机器人 | 对 Jev 时 | 对 DeepSeek 时 |\n|---|---|---|")
    for b in ["TAG-1", "TAG-2", "跟注站-1", "跟注站-2", "随机-1"]:
        v = {m: sum(h["bots_net"].get(b, 0) for h in rows[m]["hs"]) for m in rows}
        L.append(f"| {b} | {v['jev']:+,} | {v['deepseek']:+,} |")
    L.append("")

    L.append("## 动作分布\n")
    for m in ("jev", "deepseek"):
        c = Counter(a["action"] for h in rows[m]["hs"] for a in h["actions"])
        tot = sum(c.values())
        L.append(f"- {m}：" + "，".join(f"{k} {100 * v / tot:.1f}%" for k, v in c.most_common()))
    jc = Counter(a.get("choice") for h in rows["jev"]["hs"] for a in h["actions"] if a.get("choice"))
    conf = [a["conf"] for h in rows["jev"]["hs"] for a in h["actions"] if a.get("conf") is not None]
    if jc:
        L.append(f"- Jev 原始选项：" + "，".join(f"{k} {v}" for k, v in jc.most_common()) +
                 (f"；平均置信度 {S.mean(conf):.2f}" if conf else ""))
    L.append("")

    errs = Counter()
    for m in rows:
        for h in rows[m]["hs"]:
            for a in h["actions"]:
                if not a["valid"]:
                    errs[(m, (a.get("err") or "invalid")[:90])] += 1
    if errs:
        L.append("## 无效决策明细\n")
        for (m, e), n in errs.most_common(10):
            L.append(f"- {m}：{e} × {n}")
        L.append("")

    L.append("## 怎么理解这些数字\n")
    L.append("- 对手是简单规则机器人（尤其随机跟注和跟注站会大量送钱），所以两个模型的 bb/100 绝对值都会很高，不能拿去和真人或强 AI 对局比较；有意义的是两者之间的**配对差值**。")
    L.append("- 置信区间按“每副牌 6 手的总和”为独立单位计算（同一副牌的 6 手不是独立的），比按单手计算更保守、也更正确。")
    L.append("- **这比的是“直接拿来当扑克决策器”的效果。** Jev 是分类/判断模型，TypeSafe 文档明确说它不擅长算术、数学应交给代码；"
             "这里没有给任何一方算好的胜率或底池赔率，Jev 只能从 7 个粗粒度选项里挑。它的平均置信度只有 0.50，过牌/跟注偏多、加注偏少、摊牌率高（48.6% vs 29.4%），"
             "从随机跟注机器人身上赢到的钱明显少于 DeepSeek。若改成代码算胜率、让 Jev 只回答“对手范围/会不会弃牌”这类窄问题（社区的 jev-strategy 思路），结果可能完全不同。")
    L.append("- 唯一一次无效决策是一次网络 SSL 中断（不是模型输出问题），按规则回退为过牌/弃牌。")
    L.append("- 只用了一个随机种子、一套对手和一种提示词；换对手或提示方式，结论可能改变。DeepSeek 用 temperature 0.3，Jev 本身也非完全确定，重跑结果会略有不同。")
    L.append("- 原始数据：`hands_jev.jsonl`、`hands_deepseek.jsonl`（每手一行，含底牌、公共牌、每个决策、延迟、tokens、费用）；进度：`progress.json`；运行日志：`run.log`。\n")
    open(os.path.join(d, "report.md"), "w").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(*sys.argv[1:])
