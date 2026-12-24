"""The play queue: what plays now, what's next, shuffle and repeat. No Qt, so it is easy to test."""
from __future__ import annotations

import random

from .sources import Track

OFF, ALL, ONE = "off", "all", "one"


class Queue:
    def __init__(self, rng: random.Random | None = None) -> None:
        self.tracks: list[Track] = []
        self.order: list[int] = []     # play order (indexes into tracks)
        self.pos = -1                  # index into order
        self.shuffle = False
        self.repeat = OFF
        self.rng = rng or random.Random()

    # ------------------------------------------------------------ state
    @property
    def current(self) -> Track | None:
        return self.tracks[self.order[self.pos]] if 0 <= self.pos < len(self.order) else None

    def upcoming(self) -> list[Track]:
        return [self.tracks[i] for i in self.order[self.pos + 1:]]

    def __len__(self) -> int:
        return len(self.tracks)

    # ------------------------------------------------------------ filling
    def play(self, tracks: list[Track], start: int = 0) -> Track | None:
        """Replace the queue with these songs and start at `start`."""
        self.tracks = list(tracks)
        if not self.tracks:
            self.order, self.pos = [], -1
            return None
        start = max(0, min(start, len(self.tracks) - 1))
        self.order = list(range(len(self.tracks)))
        if self.shuffle:
            rest = [i for i in self.order if i != start]
            self.rng.shuffle(rest)
            self.order = [start] + rest
            self.pos = 0
        else:
            self.pos = start
        return self.current

    def add(self, tracks: list[Track]) -> None:
        """Add to the end of the queue."""
        for t in tracks:
            self.tracks.append(t)
            self.order.append(len(self.tracks) - 1)
        if self.pos < 0 and self.tracks:
            self.pos = 0

    def add_next(self, tracks: list[Track]) -> None:
        """Play these straight after the current song."""
        at = self.pos + 1
        for t in tracks:
            self.tracks.append(t)
            self.order.insert(at, len(self.tracks) - 1)
            at += 1
        if self.pos < 0 and self.tracks:
            self.pos = 0

    def remove_upcoming(self, n: int) -> None:
        """Remove the n-th upcoming song (0 = the next one)."""
        i = self.pos + 1 + n
        if self.pos < i < len(self.order):
            del self.order[i]

    def move_upcoming(self, n: int, to: int) -> None:
        a, b = self.pos + 1 + n, self.pos + 1 + to
        if self.pos < a < len(self.order) and self.pos < b < len(self.order):
            self.order.insert(b, self.order.pop(a))

    def clear_upcoming(self) -> None:
        del self.order[self.pos + 1:]

    def jump(self, n: int) -> Track | None:
        """Skip ahead to the n-th upcoming song."""
        i = self.pos + 1 + n
        if self.pos < i < len(self.order):
            self.pos = i
        return self.current

    # ------------------------------------------------------------ moving
    def next(self, auto: bool = False) -> Track | None:
        """The song after this one, or None at the end. `auto` = the song finished by itself."""
        if not self.order:
            return None
        if auto and self.repeat == ONE:
            return self.current
        if self.pos + 1 < len(self.order):
            self.pos += 1
            return self.current
        if self.repeat in (ALL, ONE):
            if self.shuffle:
                cur = self.order[self.pos]
                rest = [i for i in self.order if i != cur]
                self.rng.shuffle(rest)
                self.order = rest + [cur] if len(rest) else [cur]
            self.pos = 0
            return self.current
        return None

    def previous(self) -> Track | None:
        if self.pos > 0:
            self.pos -= 1
        elif self.repeat == ALL and self.order:
            self.pos = len(self.order) - 1
        return self.current

    def set_shuffle(self, on: bool) -> None:
        if on == self.shuffle:
            return
        self.shuffle = on
        if not self.order:
            return
        cur = self.order[self.pos] if self.pos >= 0 else None
        if on:
            rest = [i for i in self.order[self.pos + 1:]]
            self.rng.shuffle(rest)
            self.order = self.order[:self.pos + 1] + rest
        else:
            self.order = sorted(self.order)
            self.pos = self.order.index(cur) if cur is not None else 0

    def cycle_repeat(self) -> str:
        self.repeat = {OFF: ALL, ALL: ONE, ONE: OFF}[self.repeat]
        return self.repeat
