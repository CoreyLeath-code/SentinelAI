package main

import (
	"context"
	"database/sql"
	"os"
	"testing"
	"time"
)

func TestOutboxRetentionPostgres(t *testing.T) {
	ownerURL,workerURL,operatorURL:=os.Getenv("TEST_OUTBOX_OWNER_URL"),os.Getenv("TEST_OUTBOX_WORKER_URL"),os.Getenv("TEST_OUTBOX_OPERATOR_URL")
	if ownerURL=="" && workerURL=="" && operatorURL=="" {t.Skip("requires disposable PostgreSQL integration database")}
	if ownerURL=="" || workerURL=="" || operatorURL=="" {t.Fatal("all three disposable database URLs required")}
	ctx,cancel:=context.WithTimeout(context.Background(),40*time.Second)
	defer cancel()
	open:=func(dsn string)*sql.DB {
		t.Helper()
		conn,err:=sql.Open("postgres",dsn)
		if err!=nil {t.Fatal(err)}
		t.Cleanup(func(){conn.Close()})
		return conn
	}
	owner,worker,operator:=open(ownerURL),open(workerURL),open(operatorURL)
	exec:=func(query string,args ...any){
		t.Helper()
		if _,err:=owner.ExecContext(ctx,query,args...);err!=nil {t.Fatal(err)}
	}
	var count int
	if err:=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox").Scan(&count);err!=nil || count!=0 {t.Fatal("expected empty disposable queue",count,err)}
	for _,id:=range []string{"retention-ci-a","retention-ci-b"} {
		exec("INSERT INTO public.inference_logs(model_id,event_id,payload_sha256) VALUES ('ci',$1,'test')",id)
		exec("INSERT INTO public.firehose_outbox(event_id,payload,attempts) VALUES ($1,$2,$3)",id,[]byte("test\n"),maxOutboxAttempts-1)
	}
	exec("UPDATE public.firehose_outbox_budget SET pending_count=2,pending_bytes=10 WHERE singleton")
	p:=&mixedBatchPublisher{failAll:true}
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("quarantine failed",err)}
	if discarded,err:=discardExpiredOutboxEvent(ctx,operator,"retention-ci-a");err!=nil || discarded {t.Fatal("fresh dead letter discarded",err)}
	exec("UPDATE public.firehose_outbox SET dead_lettered_at=now()-interval '31 days' WHERE event_id='retention-ci-a'")
	if _,err:=worker.ExecContext(ctx,"SELECT public.discard_expired_firehose_event('retention-ci-a')");err==nil {t.Fatal("worker permitted operator discard")}
	if _,err:=operator.ExecContext(ctx,"DELETE FROM public.firehose_recovery_audit");err==nil {t.Fatal("operator can erase audit history")}
	if _,err:=worker.ExecContext(ctx,"INSERT INTO public.firehose_recovery_audit(event_id,action,actor,attempts,replay_count) VALUES ('fake','recovered','fake',0,0)");err==nil {t.Fatal("worker can forge audit entry")}
	// Force an inconsistent ledger; deletion and audit must roll back together.
	exec("UPDATE public.firehose_outbox_budget SET pending_count=0 WHERE singleton")
	if discarded,err:=discardExpiredOutboxEvent(ctx,operator,"retention-ci-a");err==nil || discarded {t.Fatal("inconsistent ledger allowed discard")}
	if err:=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox WHERE event_id='retention-ci-a'").Scan(&count);err!=nil || count!=1 {t.Fatal("rollback lost payload",count,err)}
	if err:=operator.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_recovery_audit WHERE event_id='retention-ci-a' AND action='discarded'").Scan(&count);err!=nil || count!=0 {t.Fatal("rollback left audit entry",count,err)}
	exec("UPDATE public.firehose_outbox_budget SET pending_count=2 WHERE singleton")
	if discarded,err:=discardExpiredOutboxEvent(ctx,operator,"retention-ci-a");err!=nil || !discarded {t.Fatal("expired discard failed",err)}
	if discarded,err:=discardExpiredOutboxEvent(ctx,operator,"retention-ci-a");err!=nil || discarded {t.Fatal("repeat discard accepted",err)}
	if replayed,err:=replayOutboxEvent(ctx,operator,"retention-ci-b");err!=nil || !replayed {t.Fatal("replay failed",err)}
	p.failAll=false
	p.allSuccess=true
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("recovery failed",err)}
	var bytes int64
	if err:=owner.QueryRowContext(ctx,"SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget").Scan(&count,&bytes);err!=nil || count!=0 || bytes!=0 {t.Fatal("capacity not restored",count,bytes,err)}
	var history string
	for _,tc:=range []struct{ id,want string }{
		{"retention-ci-a","quarantined:sentinel_outbox_worker,discarded:sentinel_outbox_operator"},
		{"retention-ci-b","quarantined:sentinel_outbox_worker,replayed:sentinel_outbox_operator,recovered:sentinel_outbox_worker"},
	} {
		if err:=operator.QueryRowContext(ctx,"SELECT string_agg(action||':'||actor,',' ORDER BY id) FROM public.firehose_recovery_audit WHERE event_id=$1",tc.id).Scan(&history);err!=nil || history!=tc.want {t.Fatal("durable audit mismatch",history,err)}
	}
	if err:=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.inference_logs WHERE event_id IN ('retention-ci-a','retention-ci-b')").Scan(&count);err!=nil || count!=2 {t.Fatal("primary events lost",count,err)}
}
