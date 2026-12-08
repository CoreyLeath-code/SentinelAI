"""PostgreSQL completed notification retention contract."""
import os
import unittest

import psycopg2

from incident_notifications import query


class NotificationRetentionContract(unittest.TestCase):
    def test_retention(self):
        owner = os.environ["TEST_DRIFT_OWNER_URL"]
        worker = os.environ["TEST_NOTIFICATION_WORKER_URL"]
        receiver = os.environ["TEST_NOTIFICATION_RECEIVER_URL"]
        operator = os.environ["TEST_INCIDENT_OPERATOR_URL"]
        prune = "SELECT public.prune_completed_incident_notifications()"
        health = "SELECT * FROM public.incident_notification_health()"

        admin = psycopg2.connect(owner)
        self.addCleanup(admin.close)
        with admin:
            with admin.cursor() as cur:
                cur.execute("""
                    INSERT INTO public.incident_lifecycle_audit(incident_id,action,actor,severity,detection_count)
                    SELECT i.id,'opened','ci-retention-old','medium',1
                    FROM (SELECT id FROM public.incidents ORDER BY id LIMIT 1) i
                    CROSS JOIN generate_series(1,1001)
                    RETURNING id
                """)
                old = [row[0] for row in cur.fetchall()]
                cur.execute("""
                    INSERT INTO public.incident_notification_receipts(audit_id,received_at)
                    SELECT id,now()-interval '92 days' FROM unnest(%s::bigint[]) AS ids(id)
                """, (old,))
                cur.execute("""
                    UPDATE public.incident_notification_outbox SET delivered_at=now()-interval '91 days'
                    WHERE audit_id=ANY(%s::bigint[])
                """, (old,))
                cur.execute("""
                    INSERT INTO public.incident_notification_recovery_audit(audit_id,action,actor,previous_attempts)
                    VALUES(%s,'reconciled','ci-retention-owner',10)
                """, (old[0],))
                cur.execute("""
                    INSERT INTO public.incident_lifecycle_audit(incident_id,action,actor,severity,detection_count)
                    SELECT i.id,'opened','ci-retention-'||kind,'medium',1
                    FROM (SELECT id FROM public.incidents ORDER BY id LIMIT 1) i
                    CROSS JOIN unnest(ARRAY['pending','quarantined','no-receipt','new-receipt','new-delivery']) AS kinds(kind)
                    RETURNING id,actor
                """)
                fixtures = {actor.removeprefix("ci-retention-"): identity for identity, actor in cur.fetchall()}
                cur.execute("UPDATE public.incident_notification_outbox SET quarantined_at=now()-interval '100 days',attempts=10 WHERE audit_id=%s", (fixtures["quarantined"],))
                for name in ("no-receipt", "new-receipt", "new-delivery"):
                    cur.execute("""
                        UPDATE public.incident_notification_outbox
                        SET delivered_at=CASE WHEN %s='new-delivery' THEN now() ELSE now()-interval '91 days' END
                        WHERE audit_id=%s
                    """, (name, fixtures[name]))
                cur.execute("INSERT INTO public.incident_notification_receipts(audit_id,received_at) VALUES(%s,now()),(%s,now()-interval '92 days')",
                            (fixtures["new-receipt"], fixtures["new-delivery"]))
        self.assertEqual(query(operator, health, ())[:2], (2, 1))
        self.assertTrue(query(operator, health, ())[-1])
        self.assertEqual(query(owner, prune, ())[0], 1000)
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_notification_outbox WHERE audit_id=ANY(%s::bigint[])", (old,))[0], 1)
        self.assertEqual(query(owner, prune, ())[0], 1)
        self.assertEqual(query(owner, prune, ())[0], 0)
        for table in ("incident_notification_outbox", "incident_notification_receipts"):
            # Fixed queries avoid interpolating identifiers.
            statement = {
                "incident_notification_outbox": "SELECT count(*) FROM public.incident_notification_outbox WHERE audit_id=ANY(%s::bigint[])",
                "incident_notification_receipts": "SELECT count(*) FROM public.incident_notification_receipts WHERE audit_id=ANY(%s::bigint[])",
            }[table]
            self.assertEqual(query(owner, statement, (old,))[0], 0)
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_lifecycle_audit WHERE id=ANY(%s::bigint[])", (old,))[0], 1001)
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_notification_recovery_audit WHERE audit_id=%s", (old[0],))[0], 1)
        self.assertEqual(query(owner, "SELECT count(*) FROM public.incident_notification_outbox WHERE audit_id=ANY(%s::bigint[])", (list(fixtures.values()),))[0], 5)
        self.assertFalse(query(receiver, "SELECT public.receive_incident_notification(%s)", (old[0],))[0])
        self.assertEqual(query(operator, health, ())[:2], (2, 1))
        self.assertTrue(query(operator, health, ())[-1])
        for dsn in (worker, receiver, operator):
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                query(dsn, prune, ())


if __name__ == "__main__":
    unittest.main(verbosity=2)
