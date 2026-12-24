"""Player interface and rule-based opponents."""
import random
from .equity import mc_equity, preflop_score


class Player:
    """Pluggable player. Implement act(state) -> {"action": fold|check|call|raise|allin, "amount": int}.

    "amount" for raise is the TOTAL this-street commitment to raise to (between
    legal_actions.raise.min_to and max_to). Set self.last_meta (dict) to log extra info.
    """
    name = "player"
    is_llm = False

    def __init__(self, name=None):
        if name:
            self.name = name
        self.last_meta = None

    def act(self, state):  # pragma: no cover
        raise NotImplementedError


def _raise_to(state, target):
    r = state["legal_actions"]["raise"]
    if not r:
        return None
    return {"action": "raise", "amount": int(max(r["min_to"], min(r["max_to"], target)))}


def _passive(state):
    la = state["legal_actions"]
    return {"action": "check"} if la["check"] else {"action": "fold"}


def _n_opp(state):
    return sum(1 for p in state["players"] if p["seat"] != state["seat"] and p["status"] in ("active", "all_in"))


class TightAggressiveBot(Player):
    """Plays few hands, raises when it plays; postflop bets/raises with equity, folds without."""
    name = "TAG"

    def __init__(self, name=None, seed=0):
        super().__init__(name)
        self.rng = random.Random(seed)

    def act(self, state):
        la = state["legal_actions"]
        bb = state["big_blind"]
        to_call = state["to_call"]
        pot = state["pot"]
        if state["street"] == "preflop":
            sc = preflop_score(state["hole_cards"])
            facing_raise = state["current_bet"] > bb
            late = state["position"] in ("CO", "BTN", "SB")
            if sc >= 12:
                a = _raise_to(state, state["current_bet"] * 3 if facing_raise else 3 * bb)
                return a or {"action": "call"}
            if sc >= 9 or (late and sc >= 7 and not facing_raise):
                if not facing_raise:
                    return _raise_to(state, 3 * bb) or {"action": "call"}
                if to_call <= 0.08 * state["my_stack"]:
                    return {"action": "call"}
                return _passive(state)
            return _passive(state)
        eq = mc_equity(state["hole_cards"], state["board"], _n_opp(state), sims=120, rng=self.rng)
        pot_odds = to_call / (pot + to_call) if to_call else 0
        if eq > 0.70:
            a = _raise_to(state, state["current_bet"] + int(0.75 * (pot + to_call)))
            return a or ({"action": "call"} if to_call else {"action": "check"})
        if to_call == 0:
            if eq > 0.5 or (self.rng.random() < 0.3 and _n_opp(state) == 1):
                return _raise_to(state, int(0.6 * pot)) or {"action": "check"}
            return {"action": "check"}
        if eq > pot_odds + 0.08:
            return {"action": "call"}
        return {"action": "fold"}


class LoosePassiveBot(Player):
    """Calling station: plays most hands, rarely raises (only with very strong equity)."""
    name = "LP"

    def __init__(self, name=None, seed=0):
        super().__init__(name)
        self.rng = random.Random(seed)

    def act(self, state):
        to_call = state["to_call"]
        bb = state["big_blind"]
        if state["street"] == "preflop":
            sc = preflop_score(state["hole_cards"])
            if sc >= 3 and to_call <= 6 * bb:
                return {"action": "call"} if to_call else {"action": "check"}
            if sc >= 8 and to_call <= 0.3 * state["my_stack"]:
                return {"action": "call"}
            return _passive(state)
        eq = mc_equity(state["hole_cards"], state["board"], _n_opp(state), sims=100, rng=self.rng)
        if eq > 0.85 and self.rng.random() < 0.5:
            a = _raise_to(state, state["current_bet"] + int(0.5 * state["pot"]))
            if a:
                return a
        if to_call == 0:
            return {"action": "check"}
        pot_odds = to_call / (state["pot"] + to_call)
        if eq > pot_odds - 0.05 or to_call <= 2 * bb:
            return {"action": "call"}
        return {"action": "fold"}


class RandomCallerBot(Player):
    """Random-ish: mostly calls/checks, sometimes folds or makes a random-sized raise."""
    name = "RND"

    def __init__(self, name=None, seed=0, p_fold=0.12, p_raise=0.15):
        super().__init__(name)
        self.rng = random.Random(seed)
        self.p_fold, self.p_raise = p_fold, p_raise

    def act(self, state):
        la = state["legal_actions"]
        x = self.rng.random()
        if x < self.p_raise and la["raise"]:
            r = la["raise"]
            hi = min(r["max_to"], max(r["min_to"], r["min_to"] + state["pot"]))
            return {"action": "raise", "amount": self.rng.randint(r["min_to"], hi)}
        if x < self.p_raise + self.p_fold and la["fold"]:
            return {"action": "fold"}
        return {"action": "call"} if la["call"] is not None else {"action": "check"}


class ScriptedPlayer(Player):
    """Plays a fixed list of actions (for tests)."""

    def __init__(self, name, actions):
        super().__init__(name)
        self.actions = list(actions)

    def act(self, state):
        return self.actions.pop(0) if self.actions else {"action": "check"}
