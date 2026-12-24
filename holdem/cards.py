"""Card helpers. A card is a 2-char string: rank in 23456789TJQKA + suit in shdc, e.g. 'As', 'Td'."""
import random

RANKS = "23456789TJQKA"
SUITS = "shdc"
RANK_VALUE = {r: i + 2 for i, r in enumerate(RANKS)}  # '2'->2 ... 'A'->14
FULL_DECK = [r + s for r in RANKS for s in SUITS]


def rank_of(card: str) -> int:
    return RANK_VALUE[card[0]]


def suit_of(card: str) -> str:
    return card[1]


class Deck:
    def __init__(self, rng: random.Random):
        self.cards = FULL_DECK[:]
        rng.shuffle(self.cards)

    def deal(self, n: int = 1):
        out, self.cards = self.cards[:n], self.cards[n:]
        return out

    def remove(self, cards):
        for c in cards:
            self.cards.remove(c)
