import random
from holdem.equity import (
    HAND_RANKING_169,
    HAND_PERCENTILE,
    canonical_hand,
    mc_equity,
    detect_draws,
    analyze_board_danger,
    pot_odds_from_ratio,
    analyze_spot,
)


def test_hand_ranking_covers_all_169_and_1326_combos():
    assert len(HAND_RANKING_169) == 169
    assert len(set(HAND_RANKING_169)) == 169
    assert abs(HAND_PERCENTILE["72o"] - 1.0) < 1e-9
    assert HAND_PERCENTILE["AA"] < HAND_PERCENTILE["KK"] < HAND_PERCENTILE["AKs"] < HAND_PERCENTILE["72o"]
    assert canonical_hand(["Kh", "As"]) == "AKo"
    assert canonical_hand(["9s", "Ts"]) == "T9s"
    assert canonical_hand(["7d", "7c"]) == "77"


def test_multiway_tie_splitting_is_exact():
    # Royal flush on the board -> every player ties, so 3-way (2 opponents) equity must be 1/3, not 1/2!
    board = ["As", "Ks", "Qs", "Js", "Ts"]
    eq_3way = mc_equity(["2c", "3d"], board, n_opponents=2, sims=30, rng=random.Random(1))
    assert abs(eq_3way - (1 / 3)) < 1e-6
    eq_4way = mc_equity(["2c", "3d"], board, n_opponents=3, sims=30, rng=random.Random(1))
    assert abs(eq_4way - 0.25) < 1e-6


def test_range_tightening_lowers_medium_hand_equity():
    # KQo on K-high board should have much lower equity vs tight range than vs random range
    hole = ["Kh", "Qd"]
    board = ["Ks", "9c", "8c", "7c"]
    eq_any = mc_equity(hole, board, 1, sims=1200, rng=random.Random(7), opp_range="any")
    eq_tight = mc_equity(hole, board, 1, sims=1200, rng=random.Random(7), opp_range="tight")
    assert eq_tight < eq_any


def test_detect_draws_flush_and_oesd():
    # Pure flush draw: 9 outs
    d_flush = detect_draws(["As", "Qs"], ["Ks", "7s", "2d"])
    assert d_flush["strong_outs"] == 9
    assert any("同花听牌" in x for x in d_flush["labels"])

    # Pure OESD: 8 outs (holding 9h 8d on 7c 6s 2h)
    d_oesd = detect_draws(["9h", "8d"], ["7c", "6s", "2h"])
    assert d_oesd["strong_outs"] >= 8
    assert any("两头顺" in x for x in d_oesd["labels"])

    # Combo flush + OESD: 15 clean outs (9s 8s on 7s 6s 2d -> 9 spades + 6 non-spade T/5 = 15)
    d_combo = detect_draws(["9s", "8s"], ["7s", "6s", "2d"])
    assert d_combo["strong_outs"] >= 15
    assert any("组合听牌" in x for x in d_combo["labels"])


def test_board_danger_scanner():
    wet = analyze_board_danger(["Kh", "Qd"], ["Ks", "9c", "8c", "7c"])
    assert wet["level"] == "high"
    assert "三张同花面" in wet["tags"]

    dry = analyze_board_danger(["As", "Kd"], ["Kh", "7c", "2s"])
    assert dry["level"] == "low"
    assert "干燥面" in dry["tags"]


def test_pot_odds_ratio_math():
    assert abs(pot_odds_from_ratio(0.5) - 0.25) < 1e-9
    assert abs(pot_odds_from_ratio(1.0) - (1 / 3)) < 1e-9
    assert abs(pot_odds_from_ratio(2.0) - 0.40) < 1e-9
    assert pot_odds_from_ratio(0.0) == 0.0


def test_tilt_brake_intercepts_marginal_spots():
    # Preflop trap hand facing raise in 5-max
    res_off = analyze_spot(["Kc", "9d"], [], table_size=5, position="BTN", preflop_facing="raise",
                           tilt_brake=False, sims=200, rng=random.Random(42))
    res_on = analyze_spot(["Kc", "9d"], [], table_size=5, position="BTN", preflop_facing="raise",
                          tilt_brake=True, sims=200, rng=random.Random(42))
    assert res_on["verdict"] == "fold"
    assert res_on["tilt_brake"] is True

    # Postflop one pair facing 2x overbet with tilt brake on must fold
    overbet_on = analyze_spot(["Kh", "Qd"], ["Ks", "9c", "8c", "7c"], table_size=5, active_opponents=1,
                              opp_style="tight", bet_mode="ratio", bet_ratio=2.0,
                              tilt_brake=True, sims=800, rng=random.Random(42))
    assert overbet_on["verdict"] == "fold"
    assert overbet_on["ev_per_100"] is not None
