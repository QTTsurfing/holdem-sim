"""Equity calculation, range-weighted Monte Carlo, draw/outs detection, board danger analysis,
and rational decision / tilt-brake engine for No-Limit Texas Hold'em.
"""
import random
from collections import Counter
from .cards import FULL_DECK, RANKS, rank_of, suit_of
from .evaluator import evaluate, hand_name

# Canonical 169 starting hands ordered from strongest to weakest for short-handed (4-6 max) cash games.
# Each entry is 2 chars for pairs ("AA"), or 3 chars ("AKs" suited / "AKo" offsuit).
HAND_RANKING_169 = [
    "AA", "KK", "QQ", "JJ", "AKs", "TT", "AQs", "KQs", "AJs", "AKo",
    "KJs", "ATs", "QJs", "99", "KTs", "QTs", "JTs", "AQo", "A9s", "KQo",
    "88", "A8s", "K9s", "T9s", "AJo", "Q9s", "J9s", "A5s", "A7s", "77",
    "KJo", "A4s", "A6s", "A3s", "QJo", "98s", "K8s", "A2s", "T8s", "ATo",
    "66", "K7s", "Q8s", "J8s", "87s", "KTo", "K6s", "QTo", "97s", "K5s",
    "55", "JTo", "76s", "K4s", "Q7s", "86s", "T7s", "K3s", "A9o", "K2s",
    "65s", "Q6s", "J7s", "44", "96s", "75s", "Q5s", "54s", "A8o", "K9o",
    "85s", "Q4s", "64s", "33", "T9o", "Q3s", "J6s", "T6s", "A7o", "Q9o",
    "53s", "74s", "Q2s", "22", "A5o", "J9o", "J5s", "A6o", "95s", "63s",
    "A4o", "J4s", "43s", "84s", "T5s", "A3o", "J3s", "K8o", "52s", "98o",
    "T4s", "A2o", "J2s", "73s", "T8o", "K7o", "T3s", "42s", "87o", "94s",
    "Q8o", "62s", "T2s", "K6o", "J8o", "93s", "83s", "32s", "K5o", "97o",
    "92s", "72s", "82s", "76o", "K4o", "Q7o", "86o", "K3o", "T7o", "65o",
    "K2o", "Q6o", "J7o", "75o", "54o", "96o", "Q5o", "85o", "Q4o", "64o",
    "J6o", "Q3o", "T6o", "53o", "74o", "Q2o", "J5o", "95o", "63o", "J4o",
    "43o", "84o", "T5o", "J3o", "52o", "T4o", "J2o", "73o", "T3o", "42o",
    "94o", "62o", "T2o", "93o", "83o", "32o", "92o", "82o", "72o",
]

# Weighted by actual combo counts (pairs=6, suited=4, offsuit=12; total=1326) -> percentile in (0, 1].
def _build_hand_percentiles():
    total = 0
    pct = {}
    for code in HAND_RANKING_169:
        combos = 6 if len(code) == 2 else (4 if code[2] == "s" else 12)
        total += combos
        pct[code] = total / 1326.0
    return pct

HAND_PERCENTILE = _build_hand_percentiles()

# Opponent range cutoffs (fraction of all 1326 starting combos).
OPP_RANGE_CUTOFF = {
    "tight": 0.22,   # 紧 · 稳健派 (Top 22%)
    "normal": 0.44,  # 常规朋友 (Top 44%)
    "loose": 0.72,   # 松浪 / 爱偷鸡 (Top 72%)
    "any": 1.00,     # 完全随机 (100%)
}

# Offsuit broadway/Ace hands that frequently get dominated in multiway friend games.
TRAP_OFFSUIT_HANDS = {
    "A9o", "A8o", "A7o", "A6o", "A5o", "A4o", "A3o", "A2o",
    "K9o", "K8o", "K7o", "K6o", "K5o", "K4o", "K3o", "K2o",
    "Q9o", "Q8o", "Q7o", "Q6o", "J9o", "J8o", "J7o",
}

BET_RATIO_LABELS = {
    0.0: "免费过牌",
    0.33: "1/3 池",
    0.5: "半池",
    0.67: "2/3 池",
    1.0: "满池",
    1.5: "1.5× 超池",
    2.0: "2× 超池/全下",
}


def canonical_hand(hole):
    """Return canonical 2- or 3-char hand label, e.g. 'AA', 'AKs', 'KQo'."""
    c1, c2 = hole[0], hole[1]
    r1, r2 = rank_of(c1), rank_of(c2)
    ch1, ch2 = RANKS[r1 - 2], RANKS[r2 - 2]
    if r1 == r2:
        return ch1 + ch2
    if r2 > r1:
        ch1, ch2 = ch2, ch1
    return ch1 + ch2 + ("s" if suit_of(c1) == suit_of(c2) else "o")


def hand_percentile(hole):
    """Return top-X percentile (0..1, smaller is stronger) of a 2-card starting hand."""
    return HAND_PERCENTILE[canonical_hand(hole)]


def _range_combos(deck, cutoff):
    """All 2-card combos from `deck` whose starting hand percentile <= cutoff."""
    combos = []
    n = len(deck)
    for i in range(n):
        c1 = deck[i]
        for j in range(i + 1, n):
            c2 = deck[j]
            if HAND_PERCENTILE[canonical_hand((c1, c2))] <= cutoff:
                combos.append((c1, c2))
    return combos


def _has_flush_draw(hole, board):
    """True if hole + board has 4 cards of a suit with at least 1 card from hole."""
    if len(board) >= 5:
        return False
    h_suits = {suit_of(c) for c in hole}
    counts = Counter(suit_of(c) for c in list(hole) + list(board))
    return any(n == 4 and s in h_suits for s, n in counts.items())


def _is_weak_for_bet(opp_hole, board, tight_overbet=False):
    """True if opp_hole is pure air (or weak non-top pair on tight overbet) on current board."""
    ev = evaluate(list(opp_hole) + list(board))
    cat = ev[0]
    if cat == 0:
        return not _has_flush_draw(opp_hole, board)
    if tight_overbet and cat == 1:
        max_b = max(rank_of(c) for c in board)
        pair_rank = ev[1]
        if pair_rank < max_b and not _has_flush_draw(opp_hole, board):
            return True
    return False


def _air_drop_prob(opp_range, bet_ratio):
    if bet_ratio <= 0 or opp_range == "any":
        return 0.0
    if opp_range == "tight":
        return 0.80 if bet_ratio >= 0.67 else 0.55
    if opp_range == "normal":
        return 0.50 if bet_ratio >= 1.0 else (0.30 if bet_ratio >= 0.5 else 0.15)
    if opp_range == "loose":
        return 0.15 if bet_ratio >= 1.0 else 0.0
    return 0.0


def mc_equity(hole, board, n_opponents, sims=150, rng=None, opp_range="any", bet_ratio=0.0):
    """Monte-Carlo equity with exact multi-way tie splitting and optional opponent range filtering.

    When `board` has 3-5 cards and `bet_ratio > 0`, applies postflop continuation conditioning so
    a tight friend's big bet isn't diluted by pure missed air.
    Backwards-compatible with mc_equity(hole, board, n_opponents, sims=150, rng=None).
    """
    rng = rng or random.Random()
    used = set(hole) | set(board)
    deck = [c for c in FULL_DECK if c not in used]
    need_board = 5 - len(board)
    n_opponents = max(1, min(n_opponents, (len(deck) - need_board) // 2))
    cutoff = OPP_RANGE_CUTOFF.get(opp_range, 1.0)
    use_range = cutoff < 0.999
    pool = _range_combos(deck, cutoff) if use_range else None
    air_drop = _air_drop_prob(opp_range, bet_ratio) if len(board) >= 3 else 0.0
    tight_overbet = (opp_range == "tight" and bet_ratio >= 1.2 and len(board) >= 4)
    wins = 0.0

    for _ in range(sims):
        if not use_range or not pool:
            draw = rng.sample(deck, need_board + 2 * n_opponents)
            full_board = list(board) + draw[:need_board]
            opp_hands = [draw[need_board + 2 * k: need_board + 2 * k + 2] for k in range(n_opponents)]
        else:
            picked = set()
            opp_hands = []
            pool_len = len(pool)
            for opp_idx in range(n_opponents):
                found = None
                # Apply postflop bet conditioning primarily to the betting villain (opp_idx == 0)
                apply_cond = (opp_idx == 0 and air_drop > 0.0)
                max_tries = 18 if apply_cond else 24
                for _attempt in range(max_tries):
                    c1, c2 = pool[rng.randrange(pool_len)]
                    if c1 not in picked and c2 not in picked:
                        cand = [c1, c2]
                        if apply_cond and rng.random() < air_drop and _is_weak_for_bet(cand, board, tight_overbet):
                            continue
                        found = cand
                        picked.add(c1)
                        picked.add(c2)
                        break
                if found is None:
                    rem = [c for c in deck if c not in picked]
                    found = rng.sample(rem, 2)
                    picked.update(found)
                opp_hands.append(found)
            if need_board > 0:
                rem = [c for c in deck if c not in picked]
                full_board = list(board) + rng.sample(rem, need_board)
            else:
                full_board = list(board)

        me = evaluate(list(hole) + full_board)
        opp_evals = [evaluate(oh + full_board) for oh in opp_hands]
        best_opp = max(opp_evals)
        if me > best_opp:
            wins += 1.0
        elif me == best_opp:
            tied = 1 + sum(1 for oe in opp_evals if oe == me)
            wins += 1.0 / tied
    return wins / sims


def preflop_score(hole):
    """Chen formula (roughly 0-20). >=10 premium, 7-9 good, <5 trash. Preserved for bots."""
    r1, r2 = sorted((rank_of(c) for c in hole), reverse=True)
    suited = suit_of(hole[0]) == suit_of(hole[1])
    base = {14: 10, 13: 8, 12: 7, 11: 6}.get(r1, r1 / 2)
    if r1 == r2:
        return max(5, base * 2)
    score = base
    if suited:
        score += 2
    gap = r1 - r2 - 1
    score -= {0: 0, 1: 1, 2: 2, 3: 4}.get(gap, 5)
    if gap <= 1 and r1 < 12:
        score += 1
    return score


def detect_draws(hole, board):
    """Exact 1-card out enumeration and draw detection for Flop (3) and Turn (4) boards."""
    if len(board) not in (3, 4):
        return {"outs": 0, "overcard_outs": 0, "hit_next": 0.0, "hit_river": 0.0, "labels": [], "out_cards": []}

    used = set(hole) | set(board)
    remaining = [c for c in FULL_DECK if c not in used]
    cur_eval = evaluate(list(hole) + list(board))
    cur_cat = cur_eval[0]
    hole_ranks = {rank_of(c) for c in hole}
    hole_suits = {suit_of(c) for c in hole}
    board_ranks = [rank_of(c) for c in board]
    max_board_rank = max(board_ranks)

    strong_outs = []
    overcard_outs = []
    flush_out_cards = []
    straight_out_cards = []

    for c in remaining:
        new_board = list(board) + [c]
        new_eval = evaluate(list(hole) + new_board)
        new_cat = new_eval[0]
        if new_cat <= cur_cat:
            continue

        # Ensure hero's hole cards genuinely participate in the category upgrade.
        cr = rank_of(c)
        if len(new_board) >= 5:
            board_only = evaluate(new_board)
            if new_eval <= board_only:
                continue

        if new_cat in (5, 8):  # Flush / SF
            all_suits = Counter(suit_of(x) for x in list(hole) + new_board)
            flush_suit = next((s for s, n in all_suits.items() if n >= 5), None)
            if flush_suit and flush_suit in hole_suits:
                strong_outs.append(c)
                flush_out_cards.append(c)
        elif new_cat == 4:  # Straight
            # Verify hero contributes at least one rank not already on board
            if hole_ranks - set(rank_of(x) for x in new_board):
                strong_outs.append(c)
                straight_out_cards.append(c)
        elif new_cat >= 6:  # Full house / Quads
            if cr in hole_ranks or any(r in hole_ranks for r in board_ranks):
                strong_outs.append(c)
        elif new_cat == 3:  # Trips / Set
            if cr in hole_ranks:
                strong_outs.append(c)
        elif new_cat == 2:  # Two pair
            if cr in hole_ranks:
                strong_outs.append(c)
        elif new_cat == 1 and cur_cat == 0:  # Pairing an overcard
            if cr in hole_ranks and cr > max_board_rank:
                overcard_outs.append(c)

    labels = []
    n_flush = len(flush_out_cards)
    n_straight = len(straight_out_cards)
    if n_flush >= 9 and n_straight >= 4:
        labels.append(f"超级组合听牌（同花+顺子）")
    else:
        if n_flush >= 9:
            labels.append("同花听牌（9张补牌）")
        if n_straight >= 8:
            labels.append("两头顺听牌（8张补牌）")
        elif n_straight >= 4:
            labels.append("卡顺听牌（4张补牌）")

    # Backdoor flush on flop
    if len(board) == 3 and n_flush == 0:
        suits_all = Counter(suit_of(x) for x in list(hole) + list(board))
        if any(n == 3 and s in hole_suits for s, n in suits_all.items()):
            labels.append("后门同花听牌")

    if overcard_outs and cur_cat == 0:
        n_over = len(overcard_outs)
        labels.append(f"高牌成顶对补牌（{n_over}张）")

    # Total meaningful outs: strong outs + discounted overcard outs (or counted if no strong outs)
    unique_outs = list(dict.fromkeys(strong_outs + (overcard_outs if cur_cat == 0 else [])))
    rem_n = len(remaining)
    o = len(unique_outs)
    hit_next = o / rem_n if rem_n else 0.0
    if len(board) == 3 and rem_n > 1:
        hit_river = 1.0 - ((rem_n - o) / rem_n) * ((rem_n - 1 - o) / (rem_n - 1))
    else:
        hit_river = hit_next

    return {
        "outs": o,
        "strong_outs": len(strong_outs),
        "overcard_outs": len(overcard_outs),
        "hit_next": round(hit_next, 4),
        "hit_river": round(hit_river, 4),
        "labels": labels,
        "out_cards": unique_outs,
    }


def analyze_board_danger(hole, board):
    """Detect wet/dangerous board structures that trap overconfident one-pair hands."""
    if len(board) < 3:
        return {"level": "low", "tags": [], "warnings": []}

    b_suits = Counter(suit_of(c) for c in board)
    b_ranks = [rank_of(c) for c in board]
    b_rcounts = Counter(b_ranks)
    max_suit = max(b_suits.values())
    max_rcount = max(b_rcounts.values())
    cur_cat = evaluate(list(hole) + list(board))[0]

    # Check straight density on board: max unique board ranks inside any 5-rank window
    rset = set(b_ranks)
    if 14 in rset:
        rset.add(1)
    max_window = max(sum(1 for x in range(low, low + 5) if x in rset) for low in range(1, 11))

    tags = []
    warnings = []
    score = 0

    if max_suit >= 4:
        tags.append("四张同花面")
        score += 3
        if cur_cat < 5:
            warnings.append("桌面已有4张同花，没有大单张同花时面对下注极度危险。")
    elif max_suit == 3:
        tags.append("三张同花面")
        score += 2
        if cur_cat < 5:
            warnings.append("桌面已可能成同花，单对/两对面对重注务必警惕。")
    elif max_suit == 2 and len(board) < 5:
        tags.append("听花面")
        score += 1

    if max_window >= 4:
        tags.append("四张连顺面")
        score += 3
        if cur_cat < 4:
            warnings.append("桌面4张连顺（任意单张即成顺），非顺子/葫芦切忌硬跟重注。")
    elif max_window == 3:
        tags.append("成顺可能面")
        score += 1
        if cur_cat <= 1:
            warnings.append("公共牌结构相连，顺子与两对组合多，别迷恋单对。")

    if max_rcount >= 3:
        tags.append("桌面公三条")
        score += 3
        if cur_cat < 6:
            warnings.append("桌面已有公三条，高张口袋对或暗张随时构成葫芦/四条。")
    elif max_rcount == 2:
        tags.append("桌面公对")
        score += 1
        if cur_cat < 6:
            warnings.append("桌面有公对，警惕对手三条或葫芦。")

    if not tags:
        tags.append("干燥面")

    level = "high" if score >= 3 else ("medium" if score >= 2 else "low")
    return {"level": level, "tags": tags, "warnings": warnings}


def pot_odds_from_ratio(bet_ratio):
    """Exact pot odds for a bet of size `bet_ratio * pot_before_bet`: r / (1 + 2r)."""
    if bet_ratio <= 0:
        return 0.0
    return bet_ratio / (1.0 + 2.0 * bet_ratio)


def _preflop_verdict(hole, table_size, position, facing, equity, tilt_brake):
    code = canonical_hand(hole)
    pct = HAND_PERCENTILE[code]
    is_trap = code in TRAP_OFFSUIT_HANDS

    # Dynamic looseness factor for short-handed tables (4-5 max is wider than 6-9 max)
    short_bonus = 0.07 if table_size <= 4 else (0.04 if table_size == 5 else (0.0 if table_size == 6 else -0.04))
    pos_open = {
        "UTG": 0.19, "MP": 0.24, "HJ": 0.27, "CO": 0.34, "BTN": 0.46, "SB": 0.40, "BB": 0.55
    }.get(position, 0.30) + short_bonus
    pos_call = {
        "UTG": 0.14, "MP": 0.17, "HJ": 0.20, "CO": 0.24, "BTN": 0.31, "SB": 0.22, "BB": 0.36
    }.get(position, 0.22) + short_bonus * 0.7
    pos_3bet_continue = 0.10 + (0.02 if table_size <= 5 else 0.0)

    if pct <= 0.06:
        tier = "S 顶级强牌"
    elif pct <= 0.16:
        tier = "A 优质强牌"
    elif pct <= 0.32:
        tier = "B 可玩好牌"
    elif pct <= 0.52:
        tier = "C 边缘偷盲牌"
    else:
        tier = "D 垃圾牌"

    brake_shift = 0.08 if tilt_brake else 0.0
    brake_triggered = False
    reasons = []

    if facing == "3bet":
        base_thresh = pos_3bet_continue
        eff_thresh = max(0.04, base_thresh - brake_shift * 0.5)
        if pct <= 0.045:
            verdict, tone, title = "raise", "gold", "强牌反加 / 全下价值"
            reasons.append(f"{code} 属于 {tier}（前 {pct*100:.0f}%），面对大加注具备强价值，无需退缩。")
        elif pct <= eff_thresh:
            verdict, tone, title = "call", "green", "可留 · 防守跟注"
            reasons.append(f"{code} 强度在前 {pct*100:.0f}%，{table_size}人桌面对大加注可稳健跟注看翻牌。")
        else:
            if tilt_brake and pct <= base_thresh:
                brake_triggered = True
            verdict, tone, title = "fold", "red", ("🛡️ 刹车拦截 · 建议走" if brake_triggered else "建议走 · 果断弃牌")
            reasons.append(f"面对翻前 3-Bet/大加注，{code}（前 {pct*100:.0f}%）明显落后对手强牌范围，硬跟极易陷入大底池失血。")
    elif facing == "raise":
        base_thresh = pos_call
        eff_thresh = max(0.06, base_thresh - brake_shift)
        if pct <= 0.085:
            verdict, tone, title = "raise", "gold", "强牌 3-Bet 加注"
            reasons.append(f"{code} 属于 {tier}（前 {pct*100:.0f}%），建议主动 3-Bet 隔离对手拿价值。")
        elif pct <= eff_thresh and not (tilt_brake and is_trap):
            verdict, tone, title = "call", "green", "可留 · 跟注看翻牌"
            reasons.append(f"{table_size}人桌 {position} 位拿 {code}（前 {pct*100:.0f}%），面对普通加注可跟注。")
        elif pct <= base_thresh + 0.05 and not tilt_brake and not is_trap:
            verdict, tone, title = "caution", "amber", "边缘 · 谨慎留"
            reasons.append(f"{code} 处于 {position} 位跟注边缘；仅在对手较松、筹码较深时考虑跟注，否则直接弃牌更省心。")
        else:
            if tilt_brake and (pct <= base_thresh + 0.05 or is_trap):
                brake_triggered = True
            verdict, tone, title = "fold", "red", ("🛡️ 刹车拦截 · 建议走" if brake_triggered else "建议走 · 果断弃牌")
            if is_trap:
                reasons.append(f"{code} 是典型“易被大踢脚压制的陷阱牌”，面对加注即便翻牌中顶对也常输大底池。")
            else:
                reasons.append(f"{code}（前 {pct*100:.0f}%）在 {position} 位面对加注胜率不足，弃牌是最省筹码的理性选择。")
    else:  # unopened / limped
        base_thresh = pos_open
        eff_thresh = max(0.08, base_thresh - brake_shift)
        if pct <= 0.14:
            verdict, tone, title = "raise", "gold", "强牌 · 主动加注入池"
            reasons.append(f"{code} 属于 {tier}（前 {pct*100:.0f}%），建议主动加注 2.5–3.5 倍大盲建立价值底池。")
        elif pct <= eff_thresh and not (tilt_brake and is_trap and position in ("UTG", "MP", "HJ")):
            verdict, tone, title = "raise", "green", "可留 · 推荐加注入池"
            reasons.append(f"{table_size}人短桌 {position} 位拿 {code}（前 {pct*100:.0f}%）完全可玩，主动加注优于平跟溜池。")
        elif pct <= base_thresh + 0.07 and not tilt_brake:
            verdict, tone, title = "caution", "amber", "边缘 · 视桌风决定"
            reasons.append(f"{code} 处于 {position} 位入池边缘；若后面玩家爱加注建议弃牌，若全桌爱便宜看牌可谨慎入池。")
        else:
            if tilt_brake and pct <= base_thresh + 0.07:
                brake_triggered = True
            verdict, tone, title = "fold", "red", ("🛡️ 刹车拦截 · 建议走" if brake_triggered else "建议走 · 忍住别玩")
            reasons.append(f"朋友局最怕无聊手痒入池：{code}（前 {pct*100:.0f}%）在 {position} 位长期期望为负，直接弃牌等好牌。")

    if is_trap and verdict != "fold":
        reasons.append(f"⚠️ 提醒：{code} 不同花大高牌容易在多人底池被更大踢脚压制，翻牌中单对别上头。")
    if tilt_brake:
        reasons.append("🛡️ 上头刹车已生效：已自动收紧翻前入池范围，拒绝无聊手痒与陷阱牌。")

    return {
        "verdict": verdict,
        "verdict_tone": tone,
        "verdict_title": title,
        "brake_triggered": brake_triggered,
        "preflop_code": code,
        "preflop_tier": tier,
        "preflop_pct": round(pct, 4),
        "is_trap_hand": is_trap,
        "reasons": reasons,
    }


def analyze_spot(
    hole,
    board=None,
    *,
    table_size=5,
    position="BTN",
    active_opponents=1,
    opp_style="normal",
    bet_mode="ratio",
    bet_ratio=0.5,
    pot=0.0,
    to_call=0.0,
    preflop_facing="unopened",
    tilt_brake=False,
    sims=1500,
    rng=None,
):
    """Unified rational judgment & tilt-brake analyzer for offline home games."""
    board = list(board or [])
    if len(hole) != 2:
        raise ValueError("hole must contain exactly 2 cards")
    if len(board) not in (0, 3, 4, 5):
        raise ValueError("board must contain 0, 3, 4, or 5 cards")
    if len(set(hole) | set(board)) != len(hole) + len(board):
        raise ValueError("duplicate cards in hole/board")

    rng = rng or random.Random()
    active_opponents = max(1, min(int(active_opponents), max(1, int(table_size) - 1)))

    # Determine facing bet ratio early so postflop equity can condition the betting opponent's range
    if len(board) > 0:
        if bet_mode == "exact" and to_call > 0 and pot >= 0:
            pot_odds = to_call / (pot + to_call)
            facing_bet = True
            eff_ratio = to_call / pot if pot > 0 else 2.0
        elif bet_mode == "ratio" and bet_ratio > 0:
            pot_odds = pot_odds_from_ratio(bet_ratio)
            facing_bet = True
            eff_ratio = bet_ratio
        else:
            pot_odds = 0.0
            facing_bet = False
            eff_ratio = 0.0
    else:
        pot_odds = 0.0
        facing_bet = False
        eff_ratio = 0.0

    eq = mc_equity(hole, board, active_opponents, sims=sims, rng=rng, opp_range=opp_style, bet_ratio=eff_ratio)

    # Preflop path
    if len(board) == 0:
        pf = _preflop_verdict(hole, table_size, position, preflop_facing, eq, tilt_brake)
        return {
            "street": "preflop",
            "hand_name": pf["preflop_code"],
            "hand_category": -1,
            "equity": round(eq, 4),
            "tight_equity": None,
            "pot_odds": 0.0,
            "required_equity": 0.0,
            "ev_per_100": None,
            "exact_ev": None,
            "draws": {"outs": 0, "overcard_outs": 0, "hit_next": 0.0, "hit_river": 0.0, "labels": [], "out_cards": []},
            "dangers": {"level": "low", "tags": [], "warnings": []},
            "tilt_brake": tilt_brake,
            **pf,
        }

    # Postflop path
    street = {3: "flop", 4: "turn", 5: "river"}[len(board)]
    cur_eval = evaluate(list(hole) + board)
    cur_cat = cur_eval[0]
    cur_name = hand_name(list(hole) + board)
    draws = detect_draws(hole, board)
    dangers = analyze_board_danger(hole, board)

    # Reality-check equity against tight value range if user selected normal/loose and faces a big bet
    tight_eq = None
    if opp_style != "tight":
        tight_eq = mc_equity(hole, board, active_opponents, sims=min(sims, 600), rng=rng,
                             opp_range="tight", bet_ratio=eff_ratio)

    # Tilt brake safety buffer
    base_buffer = 0.02
    brake_extra = 0.05 if tilt_brake else 0.0
    if tilt_brake and dangers["level"] == "high" and cur_cat <= 1:
        brake_extra += 0.03
    required_eq = min(0.95, pot_odds + base_buffer + brake_extra) if facing_bet else 0.0
    normal_required = min(0.95, pot_odds + base_buffer) if facing_bet else 0.0

    ev_per_100 = round(100.0 * (eq / pot_odds - 1.0), 1) if (facing_bet and pot_odds > 0) else None
    exact_ev = round(eq * (pot + to_call) - to_call, 1) if (bet_mode == "exact" and facing_bet) else None

    reasons = []
    brake_triggered = False

    if not facing_bet:
        if eq >= 0.68:
            verdict, tone, title = "raise", "gold", "强牌 · 建议主动价值下注"
            sizing = "2/3–满池（牌面潮湿，防止对手便宜买听牌）" if dangers["level"] != "low" else "1/3–半池（干燥面诱导对手跟注拿价值）"
            reasons.append(f"当前【{cur_name}】预估胜率 {eq*100:.1f}%，显著领先对手范围，建议下注 {sizing}。")
        elif eq >= 0.50:
            verdict, tone, title = "call", "green", "优势 · 可小注试探或过牌控池"
            reasons.append(f"当前【{cur_name}】胜率 {eq*100:.1f}% 略占优，可打 1/3–半池拿薄价值，或稳健过牌控池。")
        elif draws["outs"] >= 8 and street != "river" and not tilt_brake:
            verdict, tone, title = "caution", "amber", "强听牌 · 免费看牌或轻度半诈唬"
            reasons.append(f"当前拥有 {draws['outs']} 张补牌（下张命中 {draws['hit_next']*100:.0f}%），免费看牌最稳，也可小注半诈唬。")
        else:
            verdict, tone, title = "check", "blue", "免费过牌 · 控池看下一张"
            reasons.append(f"目前无需投入筹码，直接过牌免费看牌是最理性的选择，切勿无意义乱下注。")
    else:
        # Facing a bet -> core "留 or 走" decision
        if tilt_brake and eff_ratio >= 1.5 and cur_cat <= 1 and eq < required_eq + 0.06:
            verdict, tone, title = "fold", "red", "🛡️ 刹车拦截 · 拒跟超池大注"
            brake_triggered = True
            reasons.append(f"你当前只是【{cur_name}】，面对超池/全下重注且已开启上头刹车，严禁情绪化“抓偷鸡”。")
        elif eq >= 0.70 and eq >= required_eq + 0.12:
            verdict, tone, title = "raise", "gold", "强牌 · 可留并考虑价值加注"
            reasons.append(f"【{cur_name}】预估胜率 {eq*100:.1f}% 远超回本门槛 {pot_odds*100:.1f}%，不仅稳留，还适合加注扩大底池。")
        elif eq >= required_eq + 0.04:
            verdict, tone, title = "call", "green", "建议留 · 正 EV 跟注"
            reasons.append(f"预估胜率 {eq*100:.1f}% 高于底池赔率门槛 {pot_odds*100:.1f}%，属于长期正期望跟注。")
        elif eq >= required_eq - 0.02:
            verdict, tone, title = "caution", "amber", "边缘 · 谨慎留"
            reasons.append(f"预估胜率 {eq*100:.1f}% 与安全门槛 {required_eq*100:.1f}% 非常接近，仅在有强听牌或对手极爱偷鸡时考虑跟注。")
        else:
            if tilt_brake and eq >= normal_required - 0.02:
                brake_triggered = True
            verdict, tone, title = "fold", "red", ("🛡️ 刹车拦截 · 建议走" if brake_triggered else "建议走 · 负 EV 弃牌")
            if ev_per_100 is not None and ev_per_100 < 0:
                reasons.append(f"回本至少需要 {pot_odds*100:.1f}% 胜率，当前仅约 {eq*100:.1f}%——每跟 100 筹码，长期期望倒贴 {abs(ev_per_100):.0f} 筹码。")
            else:
                reasons.append(f"预估胜率 {eq*100:.1f}% 低于安全底线 {required_eq*100:.1f}%，理性选择是立刻止损弃牌。")
            reasons.append("沉没成本提醒：前面扔进底池的筹码已经不属于你了，只看此刻再掏这笔钱值不值。")

    if draws["outs"] > 0 and street != "river":
        hit_txt = f"下张 {draws['hit_next']*100:.0f}%" + (f" / 到河牌 {draws['hit_river']*100:.0f}%" if street == "flop" else "")
        reasons.append(f"听牌补牌：约 {draws['outs']} 张（{hit_txt}）。")

    if tight_eq is not None and facing_bet and eff_ratio >= 0.75 and (eq - tight_eq) >= 0.10:
        reasons.append(f"⚠️ 范围警示：若这位朋友此时只拿强牌重注，你的胜率会骤降至约 {tight_eq*100:.1f}%。")

    for w in dangers["warnings"][:2]:
        reasons.append(w)

    if tilt_brake:
        reasons.append(f"🛡️ 上头刹车已开启：跟注安全边际已自动提高至赔率 +{int((base_buffer + brake_extra)*100)}%。")

    return {
        "street": street,
        "hand_name": cur_name,
        "hand_category": cur_cat,
        "equity": round(eq, 4),
        "tight_equity": round(tight_eq, 4) if tight_eq is not None else None,
        "pot_odds": round(pot_odds, 4),
        "required_equity": round(required_eq, 4),
        "ev_per_100": ev_per_100,
        "exact_ev": exact_ev,
        "draws": draws,
        "dangers": dangers,
        "verdict": verdict,
        "verdict_tone": tone,
        "verdict_title": title,
        "brake_triggered": brake_triggered,
        "tilt_brake": tilt_brake,
        "preflop_code": canonical_hand(hole),
        "preflop_tier": None,
        "preflop_pct": round(hand_percentile(hole), 4),
        "is_trap_hand": canonical_hand(hole) in TRAP_OFFSUIT_HANDS,
        "reasons": reasons,
    }
