"""Hand evaluator for 5-7 cards.

evaluate(cards) returns a tuple (category, *tiebreakers); larger tuples are better hands.
Categories: 0 high card, 1 pair, 2 two pair, 3 trips, 4 straight, 5 flush,
6 full house, 7 quads, 8 straight flush (royal flush = A-high straight flush).
"""
from collections import Counter
from .cards import rank_of, suit_of

CATEGORY_NAMES = ["高牌", "一对", "两对", "三条", "顺子", "同花", "葫芦", "四条", "同花顺"]
CATEGORY_NAMES_EN = ["High card", "One pair", "Two pair", "Three of a kind", "Straight",
                     "Flush", "Full house", "Four of a kind", "Straight flush"]


def _straight_high(ranks_set):
    """Highest straight top-card in a set of rank values, or 0. Handles the wheel (A-2-3-4-5)."""
    rs = set(ranks_set)
    if 14 in rs:
        rs.add(1)
    for high in range(14, 4, -1):
        if all(high - i in rs for i in range(5)):
            return high
    return 0


def evaluate(cards):
    if not 5 <= len(cards) <= 7:
        raise ValueError("evaluate needs 5-7 cards")
    if len(set(cards)) != len(cards):
        raise ValueError("duplicate cards")
    ranks = [rank_of(c) for c in cards]
    suits = Counter(suit_of(c) for c in cards)

    # Flush / straight flush
    flush_suit = next((s for s, n in suits.items() if n >= 5), None)
    if flush_suit:
        fr = sorted((rank_of(c) for c in cards if suit_of(c) == flush_suit), reverse=True)
        sf = _straight_high(fr)
        if sf:
            return (8, sf)

    counts = Counter(ranks)
    # sort groups by (count, rank) desc
    groups = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)

    if groups[0][1] == 4:
        quad = groups[0][0]
        kicker = max(r for r in ranks if r != quad)
        return (7, quad, kicker)

    trips = sorted([r for r, n in counts.items() if n == 3], reverse=True)
    pairs = sorted([r for r, n in counts.items() if n == 2], reverse=True)
    if trips and (len(trips) >= 2 or pairs):
        t = trips[0]
        p = max(trips[1:] + pairs)
        return (6, t, p)

    if flush_suit:
        return (5, *fr[:5])

    st = _straight_high(ranks)
    if st:
        return (4, st)

    if trips:
        t = trips[0]
        kick = sorted((r for r in ranks if r != t), reverse=True)[:2]
        return (3, t, *kick)

    if len(pairs) >= 2:
        p1, p2 = pairs[0], pairs[1]
        kicker = max(r for r in ranks if r != p1 and r != p2)
        return (2, p1, p2, kicker)

    if pairs:
        p = pairs[0]
        kick = sorted((r for r in ranks if r != p), reverse=True)[:3]
        return (1, p, *kick)

    return (0, *sorted(ranks, reverse=True)[:5])


def hand_name(cards, lang="zh"):
    cat = evaluate(cards)[0]
    return (CATEGORY_NAMES if lang == "zh" else CATEGORY_NAMES_EN)[cat]
