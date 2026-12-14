import unittest

from p2o.rules import Requirement, Verdict, decide


class RuleTests(unittest.TestCase):
    def decide(self, *facts):
        return decide(facts, allow="yes", deny="no", success="met")

    def test_known_failure_beats_missing_and_preserves_policy_order(self):
        verdict = self.decide(
            Requirement("receipt", None, "missing"),
            Requirement("a", False, "reason_a"),
            Requirement("b", False, "reason_b"),
        )
        self.assertEqual(verdict, Verdict("no", "reason_a", ("a", "b"), ("receipt",)))

    def test_unknown_and_success_are_distinct(self):
        fact = Requirement("rule", True, "failed")
        self.assertEqual(self.decide(fact), Verdict("yes", "met", (), ()))
        self.assertEqual(self.decide(fact, Requirement("record", None, "failed", "incomplete")),
                         Verdict("unknown", "incomplete", (), ("record",)))

    def test_no_implicit_approval_or_truthiness(self):
        fact = Requirement("rule", True, "failed")
        for values in ((), (fact, fact), (Requirement("bad", "false", "bad"),), (Requirement("", True, "bad"),)):
            with self.assertRaises(ValueError):
                self.decide(*values)
