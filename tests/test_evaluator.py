import random
import pytest
from treys import Card, Evaluator as TreysEvaluator
from holdem.evaluator import evaluate, hand_name
from holdem.cards import FULL_DECK


def ev(s):
    return evaluate(s.split())


def test_categories():
    assert ev("As Ks Qs Js Ts 2c 3d")[0] == 8          # royal
    assert ev("5h 4h 3h 2h Ah Kd Kc") == (8, 5)        # steel wheel
    assert ev("9c 9d 9h 9s 2c 3d 4h")[0] == 7
    assert ev("Kc Kd Kh 2s 2c 3d 4h") == (6, 13, 2)
    assert ev("Kc Kd Kh 2s 2c 2d 4h") == (6, 13, 2)    # two trips -> full house
    assert ev("Ac 9c 7c 4c 2c Kd Qh")[0] == 5
    assert ev("Ah 2c 3d 4s 5h Kd Kc") == (4, 5)        # wheel straight
    assert ev("Th Jc Qd Ks Ah 2d 2c") == (4, 14)
    assert ev("7c 7d 7h As Kc 3d 2h") == (3, 7, 14, 13)
    assert ev("Ac Ad Kh Ks Qc Qd 2h") == (2, 14, 13, 12)  # 3 pairs -> best two + kicker
    assert ev("Ac Ad 9h 7s 5c 3d 2h") == (1, 14, 9, 7, 5)
    assert ev("Ac Jd 9h 7s 5c 3d 2h") == (0, 14, 11, 9, 7, 5)


def test_ordering_and_kickers():
    assert ev("As Ad Kc 7h 2d") > ev("Ah Ac Qc 7d 2s")      # kicker
    assert ev("6h 5h 4h 3h 2h") > ev("5d 4d 3d 2d Ad")       # 6-high SF beats steel wheel
    assert ev("2c 3c 4c 5c 7c") > ev("Ad Kd Qh Js Tc")       # flush > straight
    assert ev("2c 2d 3c 3d 3h") > ev("Ac Ad Ah Kc Qd")       # boat > trips
    assert ev("Ac Kc Qd Jh 9s") == ev("Ad Kd Qc Jc 9h")      # tie
    assert ev("As Ks Qs Js 9s 8s 7s") == (5, 14, 13, 12, 11, 9)  # 7-card flush uses best 5
    assert hand_name("As Ks Qs Js Ts".split()) == "同花顺"


def test_errors():
    with pytest.raises(ValueError):
        evaluate(["As", "Ks", "Qs", "Js"])
    with pytest.raises(ValueError):
        evaluate(["As", "As", "Qs", "Js", "Ts"])


def test_matches_treys_random_7card():
    """Compare head-to-head outcomes against the well-known treys evaluator on 20k random deals."""
    rng = random.Random(1234)
    te = TreysEvaluator()
    for _ in range(20000):
        cards = rng.sample(FULL_DECK, 9)
        board, h1, h2 = cards[:5], cards[5:7], cards[7:9]
        mine = (evaluate(h1 + board) > evaluate(h2 + board)) - (evaluate(h1 + board) < evaluate(h2 + board))
        t1 = te.evaluate([Card.new(c) for c in board], [Card.new(c) for c in h1])
        t2 = te.evaluate([Card.new(c) for c in board], [Card.new(c) for c in h2])
        theirs = (t1 < t2) - (t1 > t2)  # treys: lower is better
        assert mine == theirs, (board, h1, h2)


def test_category_matches_treys_5card():
    rng = random.Random(7)
    te = TreysEvaluator()
    # treys rank class: 1=SF ... 9=high card
    for _ in range(5000):
        c = rng.sample(FULL_DECK, 5)
        cls = te.get_rank_class(te.evaluate([Card.new(x) for x in c[:3]], [Card.new(x) for x in c[3:]]))
        assert evaluate(c)[0] == 9 - cls
