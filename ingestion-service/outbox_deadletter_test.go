package main

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"testing"
	"time"
)

func TestOutboxDeadLetterPostgres(t *testing.T) {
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
	for _,id:=range []string{"dead-ci-a","dead-ci-b"} {
		exec("INSERT INTO public.inference_logs(model_id,event_id,payload_sha256) VALUES ('ci',$1,'test')",id)
		exec("INSERT INTO public.firehose_outbox(event_id,payload,attempts) VALUES ($1,$2,$3)",id,[]byte("test\n"),maxOutboxAttempts-1)
	}
	exec("UPDATE public.firehose_outbox_budget SET pending_count=2,pending_bytes=10 WHERE singleton")
	// Simulate process loss on the last attempt of the second event.
	exec("UPDATE public.firehose_outbox SET attempts=$1,lease_token='expired',lease_until=now()-interval '1 second' WHERE event_id='dead-ci-b'",maxOutboxAttempts)
	p:=&mixedBatchPublisher{failAll:true}
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("final attempt not settled",err)}
	if len(p.items)!=1 || p.items[0].eventID!="dead-ci-a" {t.Fatal("expired final attempt was republished")}
	if err:=operator.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox WHERE dead_lettered_at IS NOT NULL").Scan(&count);err!=nil || count!=2 {t.Fatal("dead letters not retained",count,err)}
	var bytes int64
	if err:=owner.QueryRowContext(ctx,"SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget").Scan(&count,&bytes);err!=nil || count!=2 || bytes!=10 {t.Fatal("quarantine changed capacity",count,bytes,err)}
	if _,err:=claimOutbox(ctx,worker);!errors.Is(err,sql.ErrNoRows) {t.Fatal("dead letter claimed",err)}
	if _,err:=worker.ExecContext(ctx,"SELECT public.replay_firehose_event('dead-ci-a')");err==nil {t.Fatal("worker permitted operator replay")}
	if _,err:=operator.ExecContext(ctx,"SELECT payload FROM public.firehose_outbox");err==nil {t.Fatal("operator can read raw payload")}
	if _,err:=operator.ExecContext(ctx,"DELETE FROM public.firehose_outbox");err==nil {t.Fatal("operator can delete queue")}
	if _,err:=operator.ExecContext(ctx,"UPDATE public.firehose_outbox SET attempts=0");err==nil {t.Fatal("operator can directly mutate queue")}
	if replayed,err:=replayOutboxEvent(ctx,operator,"dead-ci-a");err!=nil || !replayed {t.Fatal("replay failed",err)}
	if replayed,err:=replayOutboxEvent(ctx,operator,"dead-ci-a");err!=nil || replayed {t.Fatal("active event replay accepted",err)}
	var attempts int
	var replayCount int64
	if err:=operator.QueryRowContext(ctx,"SELECT attempts,replay_count FROM public.firehose_outbox WHERE event_id='dead-ci-a'").Scan(&attempts,&replayCount);err!=nil || attempts!=0 || replayCount!=1 {t.Fatal("replay metadata invalid",attempts,replayCount,err)}
	p.failAll=false
	p.allSuccess=true
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("replayed delivery failed",err)}
	if err:=owner.QueryRowContext(ctx,"SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget").Scan(&count,&bytes);err!=nil || count!=1 || bytes!=5 {t.Fatal("replay settlement capacity mismatch",count,bytes,err)}
	if err:=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.inference_logs WHERE event_id IN ('dead-ci-a','dead-ci-b')").Scan(&count);err!=nil || count!=2 {t.Fatal("primary events lost",count,err)}
	// Drain the remaining fixture via replay, preserving test order independence.
	if replayed,err:=replayOutboxEvent(ctx,operator,"dead-ci-b");err!=nil || !replayed {t.Fatal("second replay failed",err)}
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("second delivery failed",err)}
	if err:=owner.QueryRowContext(ctx,"SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget").Scan(&count,&bytes);err!=nil || count!=0 || bytes!=0 {t.Fatal("final ledger mismatch",count,bytes,err)}

}
