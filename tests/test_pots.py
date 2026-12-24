import random
from holdem.pots import build_pots, award_pots


def test_simple_pot():
    pots = build_pots({0: 100, 1: 100, 2: 100}, set())
    assert pots == [{"amount": 300, "eligible": [0, 1, 2]}]


def test_side_pots_three_allins():
    # seat0 all-in 50, seat1 all-in 200, seat2 covers 500 (300 uncalled)
    pots = build_pots({0: 50, 1: 200, 2: 500}, set())
    assert pots == [{"amount": 150, "eligible": [0, 1, 2]},
                    {"amount": 300, "eligible": [1, 2]},
                    {"amount": 300, "eligible": [2]}]
    # shortest stack has best hand, middle beats big
    win, det = award_pots(pots, {0: (9,), 1: (5,), 2: (1,)}, button=2, n_seats=3)
    assert win == {0: 150, 1: 300, 2: 300}
    assert sum(win.values()) == 750


def test_folded_money_stays_in_pot():
    pots = build_pots({0: 10, 1: 60, 2: 60, 3: 5}, {0, 3})
    assert pots == [{"amount": 135, "eligible": [1, 2]}]


def test_folded_player_above_allin_level():
    # seat2 all-in for 30; seat0 bet 100 then folded to seat1's raise to 300
    pots = build_pots({0: 100, 1: 300, 2: 30}, {0})
    assert pots[0] == {"amount": 90, "eligible": [1, 2]}
    assert sum(p["amount"] for p in pots) == 430
    win, _ = award_pots(pots, {1: (1,), 2: (2,)}, button=0, n_seats=3)
    assert win == {2: 90, 1: 340}


def test_split_and_odd_chip():
    pots = build_pots({0: 5, 1: 10, 2: 10}, {0})   # 25 split between 1 and 2
    win, _ = award_pots(pots, {1: (3, 5), 2: (3, 5)}, button=1, n_seats=3)
    # odd chip goes to first winner left of button (seat 2)
    assert win == {2: 13, 1: 12}


def test_side_pot_split_with_main_winner():
    pots = build_pots({0: 100, 1: 400, 2: 400}, set())
    win, _ = award_pots(pots, {0: (8,), 1: (4,), 2: (4,)}, button=0, n_seats=3)
    assert win == {0: 300, 1: 300, 2: 300}


def test_conservation_random():
    rng = random.Random(3)
    for _ in range(2000):
        n = rng.randint(2, 6)
        contrib = {i: rng.choice([0, 5, 10, 50, 100, 250, 1000, rng.randint(1, 1000)]) for i in range(n)}
        live = [i for i in range(n) if contrib[i] > 0]
        if not live:
            continue
        folded = set(rng.sample(live, rng.randint(0, len(live) - 1)))
        pots = build_pots(contrib, folded)
        assert sum(p["amount"] for p in pots) == sum(contrib.values())
        strengths = {i: (rng.randint(0, 3),) for i in live if i not in folded}
        win, _ = award_pots(pots, strengths, button=0, n_seats=n)
        assert sum(win.values()) == sum(contrib.values())
        assert all(i not in folded for i in win)
