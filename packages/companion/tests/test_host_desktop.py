import unittest
from twp_companion.host_desktop import ReviewGate


class ReviewGateTests(unittest.TestCase):
    def test_explicit_decision_cannot_be_changed(self):
        for approved in (True,False):
            gate=ReviewGate()
            self.assertTrue(gate.respond(approved))
            self.assertFalse(gate.respond(not approved))
            self.assertEqual(gate.wait(0),approved)

    def test_timeout_denies_late_approval(self):
        gate=ReviewGate()
        self.assertFalse(gate.wait(0))
        self.assertFalse(gate.respond(True))

    def test_non_boolean_never_approves(self):
        gate=ReviewGate()
        gate.respond("yes")
        self.assertFalse(gate.wait(0))


if __name__=="__main__":
    unittest.main()
