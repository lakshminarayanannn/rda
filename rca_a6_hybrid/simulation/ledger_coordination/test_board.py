import unittest

from board import Board, Event, example


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.events = example()
        for e in self.events[:4]:
            self.board.append(e)

    def reject(self, event):
        before = self.board.delta(), self.board.pending()
        with self.assertRaises(ValueError):
            self.board.append(event)
        self.assertEqual(before, (self.board.delta(), self.board.pending()))

    def test_retry_and_cursor(self):
        self.board.append(self.events[0])
        self.assertEqual(self.board.delta(2), (4, self.events[2:4]))
        self.reject(Event("e1", "OBSERVE", "x", (), "different"))
        for bad in (-1, 5):
            with self.assertRaises(ValueError):
                self.board.delta(bad)

    def test_invalid_dependencies(self):
        self.reject(Event("x", "PROPOSE", "a", ("missing",), "claim"))
        self.reject(Event("x", "OBSERVE", "a", ("h1",), "fake"))
        self.reject(Event("x", "RESOLVE", "a", ("q1", "h1"), "claim"))
        self.reject(Event("x", "REQUEST", "a", ["c1"], "mutable"))

    def test_pending_probe_dedup(self):
        self.reject(Event("q2", "REQUEST", "b", ("c1",), self.events[3].value))
        self.board.append(Event("q3", "REQUEST", "b", ("c1",), "another"))
        self.assertEqual(len(self.board.pending()), 2)

    def test_correction_reopens_probe_and_replay_matches(self):
        for e in self.events[4:6]:
            self.board.append(e)
        self.assertFalse(self.board.pending())
        self.reject(Event("r2", "RESOLVE", "a", ("q1", "e2"), "duplicate"))
        for e in self.events[6:]:
            self.board.append(e)
        self.assertEqual(self.board.pending(), (self.events[3],))
        self.assertFalse(self.board.current("r1"))
        self.reject(Event("r3", "RESOLVE", "a", ("q1", "e2"), "stale"))
        other = Board()
        for e in self.board.delta()[1]:
            other.append(e)
        self.assertEqual(other.pending(), self.board.pending())
        self.assertEqual(other.delta(), self.board.delta())

    def test_invalidating_premise_retires_dependent_branch(self):
        self.board.append(self.events[4])
        self.reject(Event("f", "REFUTE", "agent", ("e1", "e2"), "vote"))
        self.board.append(Event("f", "REFUTE", "replay", ("e1", "e2"), "bad clock"))
        for e in self.events[:4]:
            self.assertFalse(self.board.current(e.key))
        self.assertTrue(self.board.current("e2"))
        self.assertFalse(self.board.pending())
        self.assertEqual(self.board.delta(4)[1][1].key, "f")
