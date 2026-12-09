"""Offline tests for soak helper functions."""
import json
import unittest
from unittest.mock import patch

from run_ingestion_soak import memory_bytes, resource_summary, sample, drive


class SoakContracts(unittest.TestCase):
    def test_memory_units(self):
        self.assertEqual(memory_bytes("18.5MiB / 512MiB"), 19398656)
        self.assertEqual(memory_bytes("2 GiB / 4 GiB"), 2147483648)
        self.assertEqual(memory_bytes("0B / 512MiB"), 0)
        with self.assertRaises((ValueError, KeyError)):
            memory_bytes("invalid")

    def test_sample_requires_all_containers(self):
        row = {"ID": "a", "Name": "replica", "CPUPerc": "12.5%",
               "MemUsage": "16MiB / 512MiB"}
        with patch("run_ingestion_soak.command", return_value=json.dumps(row)):
            result = sample(["a"], 0)
            self.assertEqual(result["containers"][0]["cpu_percent"], 12.5)
            self.assertEqual(result["containers"][0]["memory_bytes"], 16777216)
            with self.assertRaises(RuntimeError):
                sample(["a", "b"], 0)

    def test_peak_and_first_last_memory(self):
        samples = [{"containers": [{"id": "a", "name": "replica",
                                    "cpu_percent": cpu, "memory_bytes": mem}]}
                   for cpu, mem in [(10, 20), (40, 30), (5, 25)]]
        result = resource_summary(samples)[0]
        self.assertEqual(result["peak_sampled_cpu_percent"], 40)
        self.assertEqual(result["peak_sampled_memory_bytes"], 30)
        self.assertEqual(result["first_memory_bytes"], 20)
        self.assertEqual(result["last_memory_bytes"], 25)

    def test_expired_slots_are_counted_not_sent(self):
        with patch("run_ingestion_soak.time.monotonic", return_value=100), patch("run_ingestion_soak.request") as send:
            statuses, accepted, latencies, missed = drive("load-test", "fixture", 1, 10, 0)
        self.assertEqual(missed, 10)
        self.assertEqual(sum(statuses.values()), 0)
        self.assertFalse(accepted)
        self.assertFalse(latencies)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
