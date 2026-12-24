from holdem.llm import LLMPlayer, JevPlayer, parse_action_json, check_legal, jev_option_amount


def state(legal, pot=30, cb=10, to_call=10):
    return {"hand_id": 1, "street": "preflop", "seat": 0, "position": "BTN", "button_seat": 0,
            "small_blind": 5, "big_blind": 10, "hole_cards": ["As", "Kd"], "board": [], "pot": pot,
            "current_bet": cb, "to_call": to_call, "my_stack": 1000, "my_street_commit": 0,
            "players": [{"seat": 0, "name": "x", "position": "BTN", "stack": 1000, "street_commit": 0,
                         "total_commit": 0, "status": "active"}],
            "legal_actions": legal, "history": []}


LEGAL = {"fold": True, "check": False, "call": 10, "raise": {"min_to": 20, "max_to": 1000}}


class FakeChat:
    label = "fake"

    def __init__(self, text):
        self.text = text

    def chat(self, messages, temperature=0.3, max_tokens=300):
        return self.text, {"prompt_tokens": 10, "completion_tokens": 3}


def test_parse():
    assert parse_action_json('{"action":"call"}') == {"action": "call"}
    assert parse_action_json('sure: {"action":"raise","amount":40} ok') == {"action": "raise", "amount": 40}
    assert parse_action_json("I fold") is None


def test_check_legal():
    assert check_legal({"action": "raise", "amount": 30}, LEGAL)
    assert not check_legal({"action": "raise", "amount": 10}, LEGAL)
    assert not check_legal({"action": "check"}, LEGAL)


def test_llm_player_valid_and_invalid():
    p = LLMPlayer(FakeChat('{"action":"raise","amount":30}'))
    assert p.act(state(LEGAL)) == {"action": "raise", "amount": 30}
    assert p.last_meta["llm_valid"] is True
    p = LLMPlayer(FakeChat('{"action":"check"}'))
    assert p.act(state(LEGAL)) is None and p.last_meta["llm_valid"] is False
    p = LLMPlayer(FakeChat("garbage"))
    assert p.act(state(LEGAL)) is None and "unparseable" in p.last_meta["error"]


class FakeJev:
    label = "jev:fake"

    def __init__(self, choice):
        self.choice = choice
        self.last = None

    def decide(self, st, questions):
        self.last = questions
        return {"model": "jev-1.13.0", "answers": {"action": {"type": "choice", "choice": self.choice,
                "probabilities": {self.choice: 1.0}, "confidence": 1.0}}, "usage": {"input_tokens": 100}}


def test_jev_player_mapping():
    j = FakeJev("raise_large")
    p = JevPlayer(j)
    a = p.act(state(LEGAL))
    assert a == {"action": "raise", "amount": 10 + 40}  # cb + (pot + to_call)
    assert set(j.last["action"]["criteria"]) == {"fold", "call", "raise_small", "raise_medium", "raise_large", "all_in"}
    p = JevPlayer(FakeJev("check"))  # check not offered -> invalid
    assert p.act(state(LEGAL)) is None and p.last_meta["llm_valid"] is False


def test_jev_amount_clamped():
    a = jev_option_amount("raise_small", state(LEGAL, pot=15, cb=10, to_call=10))
    assert a == {"action": "raise", "amount": 20}
