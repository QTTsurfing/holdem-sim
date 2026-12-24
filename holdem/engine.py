"""No-limit Texas Hold'em table engine (6-max default)."""
import random
from .cards import Deck
from .evaluator import evaluate, hand_name
from .pots import build_pots, award_pots

STREETS = ["preflop", "flop", "turn", "river"]
POSITION_NAMES_6 = ["BTN", "SB", "BB", "UTG", "HJ", "CO"]


def position_name(seat, button, n):
    off = (seat - button) % n
    if n == 6:
        return POSITION_NAMES_6[off]
    if off == 0:
        return "BTN"
    if off == 1:
        return "SB"
    if off == 2:
        return "BB"
    return f"BTN+{off}"


class SeatState:
    def __init__(self, idx, player, stack):
        self.idx = idx
        self.player = player
        self.stack = stack
        self.rebuys = 0
        self.reset_hand()

    def reset_hand(self):
        self.hole = []
        self.folded = False
        self.street_commit = 0
        self.total_commit = 0

    @property
    def all_in(self):
        return self.stack == 0 and not self.folded and self.total_commit > 0


class Table:
    def __init__(self, players, small_blind=5, big_blind=10, starting_stack=1000,
                 rng=None, rebuy_seats=None, hero_seat=0, deck_factory=None, button=None):
        self.n = len(players)
        assert 2 <= self.n <= 10
        self.sb, self.bb = small_blind, big_blind
        self.starting_stack = starting_stack
        self.rng = rng or random.Random()
        self.seats = [SeatState(i, p, starting_stack) for i, p in enumerate(players)]
        self.rebuy_seats = set(range(self.n)) - {hero_seat} if rebuy_seats is None else set(rebuy_seats)
        self.deck_factory = deck_factory
        # button moves +1 before each hand, so start one seat behind
        self.button = (self.rng.randrange(self.n) if button is None else (button - 1)) % self.n
        self.hand_counter = 0
        self.invalid_actions = {i: 0 for i in range(self.n)}
        self.on_event = None      # optional callback(kind, table, info) for live viewers
        self.board = []
        self.history = []
        self.revealed = set()     # seats whose hole cards are shown (showdown)
        self.to_act = None

    def _emit(self, kind, **info):
        if self.on_event:
            try:
                self.on_event(kind, self, info)
            except Exception:
                pass

    # ------------------------------------------------------------------ helpers
    def _order_from(self, start):
        return [(start + k) % self.n for k in range(self.n)]

    def _live(self):
        return [s for s in self.seats if not s.folded and s.hole]

    def _can_act(self, s):
        return not s.folded and s.stack > 0 and bool(s.hole)

    def _commit(self, s, amount):
        amount = min(amount, s.stack)
        s.stack -= amount
        s.street_commit += amount
        s.total_commit += amount
        return amount

    def _pot_total(self):
        return sum(s.total_commit for s in self.seats)

    # ------------------------------------------------------------------ hand
    def play_hand(self):
        self.hand_counter += 1
        hid = self.hand_counter
        rebuys = []
        for s in self.seats:
            if s.idx in self.rebuy_seats and s.stack < self.bb:
                rebuys.append({"seat": s.idx, "from": s.stack, "to": self.starting_stack})
                s.stack = self.starting_stack
                s.rebuys += 1
        for s in self.seats:
            s.reset_hand()
        self.button = (self.button + 1) % self.n
        dealt = [s for s in self.seats if s.stack > 0]
        if len(dealt) < 2:
            return None
        deck = self.deck_factory() if self.deck_factory else Deck(self.rng)
        for s in dealt:
            s.hole = deck.deal(2)
        stacks_before = {s.idx: s.stack for s in self.seats}
        rec = {
            "hand_id": hid, "button": self.button,
            "positions": {s.idx: position_name(s.idx, self.button, self.n) for s in self.seats},
            "names": {s.idx: s.player.name for s in self.seats},
            "stacks_before": stacks_before, "rebuys": rebuys,
            "hole_cards": {s.idx: s.hole for s in dealt},
            "actions": [], "board": [],
        }
        self.history = rec["actions"]
        self.board = []
        self.revealed = set()
        self.to_act = None
        self.current_hand_id = hid

        # blinds (heads-up: button is SB)
        if self.n == 2:
            sb_seat, bb_seat = self.button, (self.button + 1) % self.n
        else:
            sb_seat, bb_seat = (self.button + 1) % self.n, (self.button + 2) % self.n
        for seat, amt, label in ((sb_seat, self.sb, "small_blind"), (bb_seat, self.bb, "big_blind")):
            s = self.seats[seat]
            if s.hole:
                put = self._commit(s, amt)
                self.history.append({"street": "preflop", "seat": seat, "name": s.player.name,
                                     "action": label, "amount": put, "to": s.street_commit})
        self._emit("hand_start", hand_id=hid)

        for street_i, street in enumerate(STREETS):
            if street_i == 1:
                self.board += deck.deal(3)
            elif street_i > 1:
                self.board += deck.deal(1)
            if street_i > 0:
                for s in self.seats:
                    s.street_commit = 0
                if len(self._live()) > 1:
                    self._emit("street", street=street)
            if len(self._live()) <= 1:
                break
            actors = [s for s in self._live() if s.stack > 0]
            # betting happens only if at least 2 can act, or one can act facing a bet
            if len(actors) >= 2 or (len(actors) == 1 and actors[0].street_commit < max(x.street_commit for x in self._live())):
                if street_i == 0:
                    first = (bb_seat + 1) % self.n
                else:
                    first = (self.button + 1) % self.n
                self._betting_round(street, first, hid, preflop=(street_i == 0))
            if len(self._live()) <= 1:
                break
        rec["board"] = self.board[:]

        # ---- settle
        contributions = {s.idx: s.total_commit for s in self.seats if s.total_commit > 0}
        folded = {s.idx for s in self.seats if s.folded}
        live = self._live()
        pots = build_pots(contributions, folded)
        if len(live) == 1:
            strengths = {live[0].idx: (0,)}
            showdown = False
        else:
            # run out the board if needed (all-in before river)
            while len(self.board) < 5:
                self.board += deck.deal(1)
            rec["board"] = self.board[:]
            strengths = {s.idx: evaluate(s.hole + self.board) for s in live}
            showdown = True
            self.revealed = {s.idx for s in live}
        winnings, details = award_pots(pots, strengths, self.button, self.n)
        for seat, amt in winnings.items():
            self.seats[seat].stack += amt
        commits = sorted(contributions.values(), reverse=True)
        uncalled = commits[0] - (commits[1] if len(commits) > 1 else 0)
        rec.update({
            "showdown": showdown,
            "showdown_hands": {s.idx: {"cards": s.hole, "hand": hand_name(s.hole + self.board)}
                               for s in live} if showdown else {},
            "pots": details, "winnings": winnings,
            "contributions": contributions,
            "total_pot": sum(contributions.values()),
            "contested_pot": sum(contributions.values()) - uncalled,
            "stacks_after": {s.idx: s.stack for s in self.seats},
            "net": {s.idx: s.stack - stacks_before[s.idx] for s in self.seats},
        })
        assert sum(rec["stacks_after"].values()) == sum(stacks_before.values()), "chip conservation"
        self.to_act = None
        self._emit("hand_end", record=rec)
        return rec

    # ------------------------------------------------------------------ betting
    def legal_actions(self, s, current_bet, last_raise, can_raise):
        to_call = max(0, current_bet - s.street_commit)
        to_call_eff = min(to_call, s.stack)
        legal = {"fold": to_call > 0, "check": to_call == 0,
                 "call": to_call_eff if to_call > 0 else None, "raise": None}
        max_to = s.street_commit + s.stack
        if can_raise and s.stack > to_call and max_to > current_bet:
            min_to = current_bet + last_raise if current_bet > 0 else max(self.bb, last_raise)
            min_to = min(min_to, max_to)
            legal["raise"] = {"min_to": min_to, "max_to": max_to}
        return legal

    def _betting_round(self, street, first, hid, preflop):
        current_bet = max(s.street_commit for s in self.seats) if preflop else 0
        if preflop:
            current_bet = max(current_bet, self.bb)
        last_raise = self.bb
        full_raise_id = 0
        acted_raise_id = {}
        order = self._order_from(first)
        needs = {i for i in order if self._can_act(self.seats[i])}
        while needs:
            progressed = False
            for i in order:
                if i not in needs:
                    continue
                s = self.seats[i]
                if len(self._live()) <= 1:
                    return
                if not self._can_act(s):
                    needs.discard(i)
                    continue
                # nobody else can respond and we have nothing to call -> stop
                others_can_act = [x for x in self._live() if x.idx != i and x.stack > 0]
                to_call = current_bet - s.street_commit
                if not others_can_act and to_call <= 0:
                    needs.discard(i)
                    continue
                can_raise = (i not in acted_raise_id) or (full_raise_id > acted_raise_id[i])
                if not others_can_act:
                    can_raise = False
                legal = self.legal_actions(s, current_bet, last_raise, can_raise)
                state = self._player_state(s, street, hid, legal, current_bet, last_raise)
                raw = None
                meta = {}
                self.to_act = i
                self._emit("to_act", seat=i)
                try:
                    s.player.last_meta = None
                    raw = s.player.act(state)
                    meta = getattr(s.player, "last_meta", None) or {}
                except Exception as e:  # player crash = invalid
                    meta = {"error": f"exception: {e!r}"}
                action, amount, valid = self._normalize(raw, legal)
                if not valid:
                    self.invalid_actions[i] += 1
                entry = {"street": street, "seat": i, "name": s.player.name, "action": action,
                         "valid": valid}
                if action == "fold":
                    s.folded = True
                elif action == "call":
                    entry["amount"] = self._commit(s, legal["call"])
                elif action == "raise":
                    put = self._commit(s, amount - s.street_commit)
                    entry["amount"] = put
                    raise_size = s.street_commit - current_bet
                    full = raise_size >= last_raise
                    current_bet = s.street_commit
                    if full:
                        last_raise = raise_size
                        full_raise_id += 1
                    entry["all_in"] = s.stack == 0
                    entry["full_raise"] = full
                    for j in order:
                        if j != i and self._can_act(self.seats[j]):
                            needs.add(j)
                entry["to"] = s.street_commit
                entry["pot_after"] = self._pot_total()
                if meta:
                    entry["meta"] = meta
                self.history.append(entry)
                self.to_act = None
                self._emit("action", entry=entry)
                acted_raise_id[i] = full_raise_id
                needs.discard(i)
                progressed = True
            if not progressed:
                break

    def _normalize(self, raw, legal):
        """Map a player's output to a legal action. Invalid -> check if possible, else fold."""
        fallback = ("check", 0, False) if legal["check"] else ("fold", 0, False)
        if not isinstance(raw, dict):
            return fallback
        a = str(raw.get("action", "")).lower().strip()
        amt = raw.get("amount")
        if a in ("bet",):
            a = "raise"
        if a in ("allin", "all_in", "all-in", "shove"):
            if legal["raise"]:
                return "raise", legal["raise"]["max_to"], True
            if legal["call"] is not None:
                return "call", legal["call"], True
            return fallback
        if a == "fold":
            return ("fold", 0, True) if legal["fold"] else ("check", 0, True)  # folding for free = check
        if a == "check":
            return ("check", 0, True) if legal["check"] else fallback
        if a == "call":
            if legal["call"] is not None:
                return "call", legal["call"], True
            return ("check", 0, True) if legal["check"] else fallback
        if a == "raise":
            r = legal["raise"]
            if not r:
                return fallback
            try:
                amt = int(round(float(amt)))
            except (TypeError, ValueError):
                return fallback
            if r["min_to"] <= amt <= r["max_to"]:
                return "raise", amt, True
            return fallback
        return fallback

    def _player_state(self, s, street, hid, legal, current_bet, last_raise):
        return {
            "hand_id": hid, "street": street, "seat": s.idx,
            "position": position_name(s.idx, self.button, self.n),
            "button_seat": self.button, "small_blind": self.sb, "big_blind": self.bb,
            "hole_cards": s.hole[:], "board": self.board[:],
            "pot": self._pot_total(), "current_bet": current_bet,
            "to_call": legal["call"] or 0, "my_stack": s.stack,
            "my_street_commit": s.street_commit,
            "players": [{"seat": x.idx, "name": x.player.name,
                         "position": position_name(x.idx, self.button, self.n),
                         "stack": x.stack, "street_commit": x.street_commit,
                         "total_commit": x.total_commit,
                         "status": "folded" if x.folded else ("all_in" if x.stack == 0 and x.hole else
                                                               ("active" if x.hole else "sitting_out"))}
                        for x in self.seats],
            "legal_actions": legal,
            "history": [{k: v for k, v in h.items() if k not in ("meta", "valid", "pot_after")}
                        for h in self.history],
        }
