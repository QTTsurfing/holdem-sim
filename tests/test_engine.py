import random
from holdem.engine import Table
from holdem.players import ScriptedPlayer, TightAggressiveBot, LoosePassiveBot, RandomCallerBot, Player


class FixedDeck:
    """Deals hole cards to seats in order of table seat list (dealt seats), then board."""
    def __init__(self, cards):
        self.cards = list(cards)

    def deal(self, n=1):
        out, self.cards = self.cards[:n], self.cards[n:]
        return out


def make_table(players, stacks, cards, button=0, sb=5, bb=10):
    t = Table(players, sb, bb, 1000, rng=random.Random(0), rebuy_seats=[],
              deck_factory=lambda: FixedDeck(cards), button=button)
    for s, st in zip(t.seats, stacks):
        s.stack = st
    return t


def test_three_way_allin_side_pots():
    # button=0, SB=1, BB=2, first to act preflop = 0
    p0 = ScriptedPlayer("p0", [{"action": "allin"}])
    p1 = ScriptedPlayer("p1", [{"action": "allin"}])
    p2 = ScriptedPlayer("p2", [{"action": "call"}])
    # hole: p0 AA, p1 KK, p2 QQ ; board blanks
    cards = ["As", "Ah", "Ks", "Kh", "Qs", "Qh", "2c", "7d", "9h", "3s", "4d"]
    t = make_table([p0, p1, p2], [100, 300, 1000], cards)
    rec = t.play_hand()
    assert rec["showdown"]
    # main 300 to p0, side (300-100)*2=400 to p1, p2 gets back nothing extra (called 300)
    assert rec["stacks_after"] == {0: 300, 1: 400, 2: 700}
    assert sum(rec["stacks_after"].values()) == 1400


def test_uncalled_bet_returned_and_fold_win():
    p0 = ScriptedPlayer("p0", [{"action": "raise", "amount": 30}])
    p1 = ScriptedPlayer("p1", [{"action": "fold"}])
    p2 = ScriptedPlayer("p2", [{"action": "fold"}])
    t = make_table([p0, p1, p2], [1000, 1000, 1000], ["As", "Ah", "Ks", "Kh", "Qs", "Qh"])
    rec = t.play_hand()
    assert not rec["showdown"]
    assert rec["net"] == {0: 15, 1: -5, 2: -10}
    assert rec["contested_pot"] == 25


def test_bb_option_and_min_raise():
    seen = {}

    class Probe(Player):
        def __init__(self, name, acts):
            super().__init__(name)
            self.acts = acts

        def act(self, state):
            seen.setdefault(self.name, []).append(state["legal_actions"])
            return self.acts.pop(0) if self.acts else {"action": "check"}

    p0 = Probe("btn", [{"action": "call"}])
    p1 = Probe("sb", [{"action": "call"}])
    p2 = Probe("bb", [{"action": "raise", "amount": 25}])  # illegal: min raise-to is 20? no -> 20 ok, 25 ok
    t = make_table([p0, p1, p2], [1000] * 3, ["As", "Ah", "Ks", "Kh", "Qs", "Qh"] + ["2c", "7d", "9h", "3s", "4d"])
    t.play_hand()
    bb_legal = seen["bb"][0]
    assert bb_legal["check"] is True and bb_legal["fold"] is False
    assert bb_legal["raise"] == {"min_to": 20, "max_to": 1000}
    # after BB raises to 25 (raise of 15), btn faces min re-raise to 40
    assert seen["btn"][1]["raise"]["min_to"] == 40
    assert seen["btn"][1]["call"] == 15


def test_incomplete_allin_does_not_reopen():
    # btn raises to 100, sb shorts all-in to 150 (raise of 50 < 90), bb folds; btn can only call/fold
    seen = []

    class Btn(Player):
        def __init__(self):
            super().__init__("btn")
            self.n = 0

        def act(self, state):
            self.n += 1
            if self.n == 1:
                return {"action": "raise", "amount": 100}
            seen.append(state["legal_actions"])
            return {"action": "call"}

    sb = ScriptedPlayer("sb", [{"action": "allin"}])
    bb = ScriptedPlayer("bb", [{"action": "fold"}])
    t = make_table([Btn(), sb, bb], [1000, 150, 1000],
                   ["As", "Ah", "Ks", "Kh", "Qs", "Qh", "2c", "7d", "9h", "3s", "4d"])
    rec = t.play_hand()
    assert seen and seen[0]["raise"] is None and seen[0]["call"] == 50
    assert sum(rec["stacks_after"].values()) == 2150


def test_invalid_action_fallback():
    p0 = ScriptedPlayer("p0", [{"action": "raise", "amount": 5}])  # below min -> invalid -> fold
    p1 = ScriptedPlayer("p1", [{"action": "call"}])
    p2 = ScriptedPlayer("p2", [{"action": "check"}])
    t = make_table([p0, p1, p2], [1000] * 3, ["As", "Ah", "Ks", "Kh", "Qs", "Qh"] + ["2c", "7d", "9h", "3s", "4d"])
    rec = t.play_hand()
    first = [a for a in rec["actions"] if a["seat"] == 0][0]
    assert first["action"] == "fold" and first["valid"] is False
    assert t.invalid_actions[0] == 1


def test_blinds_rotate_and_conservation_with_bots():
    rng = random.Random(5)
    players = [TightAggressiveBot("a", 1), LoosePassiveBot("b", 2), RandomCallerBot("c", 3),
               TightAggressiveBot("d", 4), LoosePassiveBot("e", 5), RandomCallerBot("f", 6)]
    t = Table(players, 5, 10, 1000, rng=rng, rebuy_seats=range(6))
    buttons = []
    for _ in range(300):
        before = sum(s.stack for s in t.seats)
        rec = t.play_hand()
        buttons.append(rec["button"])
        rebuy = sum(r["to"] - r["from"] for r in rec["rebuys"])
        assert sum(rec["stacks_after"].values()) == before + rebuy
        assert all(v >= 0 for v in rec["stacks_after"].values())
        sb = [a for a in rec["actions"] if a["action"] == "small_blind"][0]
        bb = [a for a in rec["actions"] if a["action"] == "big_blind"][0]
        assert sb["seat"] == (rec["button"] + 1) % 6 and bb["seat"] == (rec["button"] + 2) % 6
        assert sum(t.invalid_actions.values()) == 0
    assert all((b2 - b1) % 6 == 1 for b1, b2 in zip(buttons, buttons[1:]))


def test_heads_up_button_is_small_blind():
    p0 = ScriptedPlayer("p0", [{"action": "fold"}])
    p1 = ScriptedPlayer("p1", [])
    t = make_table([p0, p1], [1000, 1000], ["As", "Ah", "Ks", "Kh"], button=0)
    rec = t.play_hand()
    assert rec["net"] == {0: -5, 1: 5}
