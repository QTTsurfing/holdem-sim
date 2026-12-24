"""Quick Monte-Carlo equity and a preflop hand score (used by rule-based bots)."""
import random
from .cards import FULL_DECK, rank_of, suit_of
from .evaluator import evaluate


def mc_equity(hole, board, n_opponents, sims=150, rng=None):
    rng = rng or random.Random()
    used = set(hole) | set(board)
    deck = [c for c in FULL_DECK if c not in used]
    need_board = 5 - len(board)
    n_opponents = max(1, n_opponents)
    wins = 0.0
    for _ in range(sims):
        draw = rng.sample(deck, need_board + 2 * n_opponents)
        full_board = board + draw[:need_board]
        me = evaluate(hole + full_board)
        best_opp = max(evaluate(draw[need_board + 2 * k: need_board + 2 * k + 2] + full_board)
                       for k in range(n_opponents))
        if me > best_opp:
            wins += 1
        elif me == best_opp:
            wins += 0.5
    return wins / sims


def preflop_score(hole):
    """Chen formula (roughly 0-20). >=10 premium, 7-9 good, <5 trash."""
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
