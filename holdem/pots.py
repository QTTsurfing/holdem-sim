"""Side-pot construction and pot awarding (pure functions, easy to test)."""


def build_pots(contributions, folded):
    """contributions: {seat: total chips put in this hand}; folded: set of seats that folded.

    Returns a list of pots [{"amount": int, "eligible": [seats]}], main pot first.
    Chips from folded players stay in the pots but folded players are never eligible.
    A layer whose only eligible player is the one who put it in is an uncalled bet (returned).
    """
    levels = sorted({c for s, c in contributions.items() if c > 0 and s not in folded})
    pots = []
    prev = 0
    for lvl in levels:
        amount = 0
        for s, c in contributions.items():
            amount += max(0, min(c, lvl) - prev)
        eligible = sorted(s for s, c in contributions.items() if s not in folded and c >= lvl)
        if amount > 0:
            if pots and pots[-1]["eligible"] == eligible:
                pots[-1]["amount"] += amount
            else:
                pots.append({"amount": amount, "eligible": eligible})
        prev = lvl
    # chips from folded players above the highest live level (can happen if everyone else folded
    # after a bigger bet) go to the last pot
    total = sum(contributions.values())
    assigned = sum(p["amount"] for p in pots)
    if total > assigned:
        if pots:
            pots[-1]["amount"] += total - assigned
        else:
            raise ValueError("chips in pot but no live player")
    return pots


def seats_clockwise_from(button, seats, n_seats):
    """Order seats starting with the first seat left of the button."""
    return sorted(seats, key=lambda s: (s - button - 1) % n_seats)


def award_pots(pots, strengths, button, n_seats):
    """strengths: {seat: comparable hand strength} for live (non-folded) players.

    Returns ({seat: chips won}, details list). Ties split evenly; odd chips go to the winner(s)
    closest to the left of the button.
    """
    winnings = {}
    details = []
    for i, pot in enumerate(pots):
        live = [s for s in pot["eligible"] if s in strengths]
        if not live:
            raise ValueError("pot with no eligible live player")
        best = max(strengths[s] for s in live)
        winners = seats_clockwise_from(button, [s for s in live if strengths[s] == best], n_seats)
        share, rem = divmod(pot["amount"], len(winners))
        for j, w in enumerate(winners):
            winnings[w] = winnings.get(w, 0) + share + (1 if j < rem else 0)
        details.append({"pot_index": i, "amount": pot["amount"], "eligible": pot["eligible"],
                        "winners": winners})
    return winnings, details
