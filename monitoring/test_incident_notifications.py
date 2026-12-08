"""Real PostgreSQL and private HTTP incident delivery contract."""
import http.client
import json
import os
import threading
import unittest
import uuid

import psycopg2

from incident_notifications import ReceiptServer, deliver_one, query


class IncidentNotificationContract(unittest.TestCase):
    def test_durable_delivery(self):
        owner = os.environ["TEST_DRIFT_OWNER_URL"]
        worker = os.environ["TEST_NOTIFICATION_WORKER_URL"]
        receiver = os.environ["TEST_NOTIFICATION_RECEIVER_URL"]
        token = "n" * 64
        claim = "SELECT * FROM public.claim_incident_notification(%s::uuid)"
        settle = "SELECT public.settle_incident_notification(%s,%s::uuid,%s)"
        service = ReceiptServer(("127.0.0.1", 0), receiver, token)
        thread = threading.Thread(target=service.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(service.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(service.shutdown)
        port = service.server_address[1]

        def post(identity, credential=token):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("POST", "/incident-notifications", json.dumps({"audit_id": identity}),
                             {"Authorization": "Bearer " + credential, "Content-Type": "application/json"})
                return conn.getresponse().status
            finally:
                conn.close()

        expected = query(owner, "SELECT count(*) FROM public.incident_lifecycle_audit", ())[0]
        self.assertGreaterEqual(expected, 4)
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_notification_outbox", ())[0], expected)
        self.assertEqual(post(1, "wrong"), 401)
        self.assertEqual(post(True), 400)
        self.assertEqual(post(9223372036854775807), 404)

        # Receiver outage: a real HTTP 503 must leave intent pending.
        service.dsn = "postgresql://127.0.0.1:1/unavailable"
        self.assertEqual(deliver_one(worker, "127.0.0.1", port, token), "retry")
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_notification_receipts", ())[0], 0)
        query(owner, "UPDATE public.incident_notification_outbox SET next_attempt_at=now() RETURNING audit_id", ())
        service.dsn = receiver

        # Simulate worker crash after durable receipt, before settlement.
        old_token = str(uuid.uuid4())
        audit_id, _ = query(worker, claim, (old_token,))
        self.assertEqual(post(audit_id), 204)
        query(owner, "UPDATE public.incident_notification_outbox SET lease_until=now()-interval '1 second' WHERE audit_id=%s RETURNING audit_id", (audit_id,))
        self.assertFalse(query(worker, settle, (audit_id, old_token, True))[0])
        # A replacement worker can retry; the persisted receiver deduplicates.
        for _ in range(expected):
            self.assertEqual(deliver_one(worker, "127.0.0.1", port, token), "delivered")
        self.assertEqual(deliver_one(worker, "127.0.0.1", port, token), "idle")
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_notification_receipts", ())[0], expected)
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_notification_outbox WHERE delivered_at IS NOT NULL", ())[0], expected)
        self.assertEqual(query(owner, """
            SELECT count(*) FROM public.incident_notification_receipts r
            JOIN public.incident_lifecycle_audit a ON a.id=r.audit_id WHERE a.action='resolved'
        """, ())[0], query(owner, "SELECT count(*) FROM public.incident_lifecycle_audit WHERE action='resolved'", ())[0])

        # Separate fixture proves the terminal attempt and stale lease fencing.
        identity = query(owner, """
            INSERT INTO public.incident_lifecycle_audit(incident_id,action,actor,severity,detection_count)
            SELECT id,'opened','ci-fixture','medium',1 FROM public.incidents ORDER BY id LIMIT 1
            RETURNING id
        """, ())[0]
        query(owner, "UPDATE public.incident_notification_outbox SET attempts=9 WHERE audit_id=%s RETURNING audit_id", (identity,))
        lease = str(uuid.uuid4())
        self.assertEqual(query(worker, claim, (lease,)), (identity, 10))
        self.assertFalse(query(worker, settle, (identity, lease, True))[0])
        self.assertTrue(query(worker, settle, (identity, lease, False))[0])
        self.assertIsNotNone(query(owner, "SELECT quarantined_at FROM public.incident_notification_outbox WHERE audit_id=%s", (identity,))[0])
        self.assertEqual(deliver_one(worker, "127.0.0.1", port, token), "idle")

        for dsn, sql in [
            (worker, "SELECT * FROM public.incident_lifecycle_audit"),
            (worker, "SELECT public.receive_incident_notification(1)"),
            (receiver, "SELECT * FROM public.incident_notification_outbox"),
            (receiver, "DELETE FROM public.incident_notification_receipts"),
            (receiver, "SELECT public.claim_incident_notification(NULL)"),
        ]:
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                query(dsn, sql, ())


if __name__ == "__main__":
    unittest.main(verbosity=2)
