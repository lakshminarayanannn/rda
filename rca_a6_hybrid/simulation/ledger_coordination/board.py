"""Offline, single-writer, post-merge coordination model. No publication authority."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    key: str
    kind: str
    actor: str
    refs: tuple[str, ...] = ()
    value: str = ""  # Receipt ID, claim, probe fingerprint, or reason


class Board:
    """One frozen incident per board. References point strictly backwards."""

    def __init__(self):
        self._events = {}
        self._stale = set()

    def delta(self, cursor=0):
        if not 0 <= cursor <= len(self._events):
            raise ValueError("invalid cursor")
        return len(self._events), tuple(self._events.values())[cursor:]

    def current(self, key):
        return key in self._events and key not in self._stale

    def pending(self):
        closed = {e.refs[0] for e in self._events.values()
                  if e.kind == "RESOLVE" and self.current(e.key)}
        return tuple(e for e in self._events.values()
                     if e.kind == "REQUEST" and self.current(e.key) and e.key not in closed)

    def append(self, event):
        """Idempotent retry by key. Invalid writes leave the board unchanged."""
        e = event
        if not isinstance(e, Event) or not isinstance(e.refs, tuple):
            raise ValueError("immutable event required")
        if any(not isinstance(x, str) or not x.strip()
               for x in (e.key, e.actor, e.value, *e.refs)):
            raise ValueError("non-empty string fields required")
        if e.key in self._events:
            if self._events[e.key] != e:
                raise ValueError("conflicting retry")
            return
        if any(not self.current(r) for r in e.refs):
            raise ValueError("missing or stale dependency")
        kinds = tuple(self._events[r].kind for r in e.refs)
        if e.kind == "OBSERVE":
            valid = not kinds
        elif e.kind == "PROPOSE":
            valid = bool(kinds) and set(kinds) <= {"OBSERVE", "PROPOSE"}
        elif e.kind == "CHALLENGE":
            valid = kinds == ("PROPOSE",)
        elif e.kind == "REQUEST":
            valid = kinds == ("CHALLENGE",) and all(
                p.value != e.value for p in self.pending())
        elif e.kind == "RESOLVE":
            valid = (kinds == ("REQUEST", "OBSERVE")
                     and self._events[e.refs[0]] in self.pending())
        elif e.kind == "REFUTE":
            # Accepted correction supplied by the fixture, never an agent vote.
            valid = (e.actor == "replay" and kinds in
                     (("OBSERVE", "OBSERVE"), ("PROPOSE", "OBSERVE"))
                     and e.refs[0] != e.refs[1])
        else:
            valid = False
        if not valid:
            raise ValueError("invalid event or duplicate work")
        if e.kind == "REFUTE":
            self._stale.add(e.refs[0])
            # Append order is topological. Corrections remain historical facts.
            for prior in self._events.values():
                if prior.kind != "REFUTE" and self._stale.intersection(prior.refs):
                    self._stale.add(prior.key)
        self._events[e.key] = e


def example():
    return (
        Event("e1", "OBSERVE", "investigator", (), "receipt:timeout"),
        Event("h1", "PROPOSE", "investigator", ("e1",), "Timer is faulty"),
        Event("c1", "CHALLENGE", "reviewer", ("h1",), "Was the input stale?"),
        Event("q1", "REQUEST", "reviewer", ("c1",), "snapshot1:writer:key7"),
        Event("e2", "OBSERVE", "investigator", (), "receipt:writer"),
        Event("r1", "RESOLVE", "investigator", ("q1", "e2"), "Writer found"),
        Event("e3", "OBSERVE", "reviewer", (), "receipt:wrong-process"),
        Event("f1", "REFUTE", "replay", ("e2", "e3"), "Wrong process ID"),
    )


if __name__ == "__main__":
    board = Board()
    for event in example():
        board.append(event)
        print(event.key, event.kind, "pending", [q.key for q in board.pending()])
