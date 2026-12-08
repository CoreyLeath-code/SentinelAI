"""Bounded receiver validation and retry/deduplication contract."""
from ipaddress import IPv4Address
import unittest
from unittest.mock import patch

import alert_sink


def payload(status="firing", start="2026-01-01T00:00:00Z"):
    return {"version": "4", "alerts": [{"fingerprint": "0123456789abcdef",
                                       "startsAt": start, "status": status}]}


class ReceiverContract(unittest.TestCase):
    def test_explicit_private_bind(self):
        self.assertEqual(alert_sink.bind_address("127.0.0.1"), "127.0.0.1")
        with patch.object(alert_sink.socket, "gethostbyname", return_value="172.20.0.3"):
            self.assertEqual(alert_sink.bind_address("alert-sink"), "172.20.0.3")
        # Address zero is the wildcard boundary value; DNS is mocked, never bound.
        for address in (str(IPv4Address(0)), "8.8.8.8", "224.0.0.1", "169.254.1.1"):
            with patch.object(alert_sink.socket, "gethostbyname", return_value=address):
                with self.assertRaises(ValueError):
                    alert_sink.bind_address("invalid")

    def test_retry_and_transition_deduplication(self):
        state = alert_sink.NotificationState(fail_first=True)
        self.assertFalse(state.accept(payload()))
        self.assertEqual(state.firing, 0)
        self.assertTrue(state.accept(payload()))
        self.assertTrue(state.accept(payload()))
        self.assertTrue(state.accept(payload("resolved")))
        self.assertTrue(state.accept(payload("resolved")))
        self.assertEqual((state.firing, state.resolved, state.duplicates, state.failures), (1, 1, 2, 1))
        self.assertTrue(state.accept(payload(start="2026-01-02T00:00:00Z")))
        self.assertEqual(state.firing, 2)

    def test_atomic_validation_and_bounded_memory(self):
        state = alert_sink.NotificationState()
        bad = payload()
        bad["alerts"].append({"status": "unknown"})
        with self.assertRaises(ValueError):
            state.accept(bad)
        self.assertEqual(state.requests, 0)
        with self.assertRaises(ValueError):
            state.accept({**payload(), "truncatedAlerts": 1})
        with patch.object(alert_sink, "MAX_TRANSITIONS", 2):
            for day in range(1, 4):
                state.accept(payload(start=f"2026-01-0{day}T00:00:00Z"))
            self.assertEqual(state.stats()["remembered"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
