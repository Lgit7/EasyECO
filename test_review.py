import unittest
from copy import deepcopy
from review import review


class Remap(unittest.TestCase):
    def setUp(self):
        self.old = {"J1": {"pins": {"1": "GND", "2": "TX"}}, "U1": {"x": 10}}
        self.new = deepcopy(self.old)
        self.goal = {"1": "TX", "2": "GND"}
        self.new["J1"]["pins"] = self.goal.copy()

    def check(self):
        return review(self.old, self.new, "J1", self.goal)

    def test_allowed(self):
        self.assertEqual(self.check(), [])

    def test_locked(self):
        self.new["U1"]["x"] += 1
        self.assertEqual(self.check(), ["locked: U1"])

    def test_miswire(self):
        self.new["J1"]["pins"]["2"] = "TX"
        self.assertEqual(self.check(), ["pin map: J1"])

    def test_missing(self):
        del self.new["J1"]
        self.assertEqual(self.check(), ["missing evidence"])
