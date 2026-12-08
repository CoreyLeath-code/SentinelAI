package main

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"sync"
	"testing"
	"time"
)

type fakeOutboxPublisher struct {
	fail bool
	calls int
}

func (p *fakeOutboxPublisher) publishBytes(_ context.Context, payload []byte) error {
	p.calls++
	if len(payload)==0 || p.fail {
		return errors.New("simulated publish failure")
	}
	return nil
}

func TestOutboxRetryDelay(t *testing.T) {
	for _, tc:=range []struct{attempts int; seconds int}{
		{0,1},{1,1},{2,2},{9,256},{1000000,256},
	} {
		if got:=retryDelay(tc.attempts);got!=time.Duration(tc.seconds)*time.Second {
			t.Fatalf("attempt %d: %s",tc.attempts,got)
		}
	}
}

func TestOutboxWorkerPostgres(t *testing.T) {
	ownerURL,workerURL:=os.Getenv("TEST_OUTBOX_OWNER_URL"),os.Getenv("TEST_OUTBOX_WORKER_URL")
	if ownerURL=="" && workerURL=="" {
		t.Skip("requires disposable PostgreSQL integration database")
	}
	if ownerURL=="" || workerURL=="" {
		t.Fatal("both disposable database URLs required")
	}
	ctx,cancel:=context.WithTimeout(context.Background(),30*time.Second)
	defer cancel()
	owner,err:=sql.Open("postgres",ownerURL)
	if err!=nil {t.Fatal(err)}
	defer owner.Close()
	worker,err:=sql.Open("postgres",workerURL)
	if err!=nil {t.Fatal(err)}
	defer worker.Close()
	exec:=func(query string,args ...any) {
		t.Helper()
		if _,err:=owner.ExecContext(ctx,query,args...);err!=nil {t.Fatal(err)}
	}
	// This job creates a fresh isolated warehouse. Refuse a nonempty queue.
	var count int
	if err=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox").Scan(&count);err!=nil || count!=0 {
		t.Fatalf("expected empty disposable outbox: count=%d err=%v",count,err)
	}
	for _,id:=range []string{"worker-ci-a","worker-ci-b"} {
		exec("INSERT INTO public.inference_logs(model_id,event_id,payload_sha256) VALUES ('ci',$1,'test')",id)
		exec("INSERT INTO public.firehose_outbox(event_id,payload) VALUES ($1,$2)",id,[]byte("test\n"))
	}
	exec("UPDATE public.firehose_outbox_budget SET pending_count=2,pending_bytes=10 WHERE singleton")
	// Two replicas cannot claim the same record.
	var wg sync.WaitGroup
	items:=make([]outboxDelivery,2)
	errs:=make([]error,2)
	for i:=range items {
		wg.Add(1)
		go func(i int){defer wg.Done();items[i],errs[i]=claimOutbox(ctx,worker)}(i)
	}
	wg.Wait()
	if errs[0]!=nil || errs[1]!=nil || items[0].eventID==items[1].eventID {
		t.Fatalf("concurrent claims failed: %v",errs)
	}
	if _,err=claimOutbox(ctx,worker);!errors.Is(err,sql.ErrNoRows) {
		t.Fatalf("expected no eligible records: %v",err)
	}
	// Simulate a crashed worker and verify stale lease fencing.
	exec("UPDATE public.firehose_outbox SET lease_until=now()-interval '1 second' WHERE event_id=$1",items[0].eventID)
	reclaimed,err:=claimOutbox(ctx,worker)
	if err!=nil || reclaimed.eventID!=items[0].eventID || reclaimed.token==items[0].token {
		t.Fatalf("reclaim failed: %v",err)
	}
	if err=completeOutbox(ctx,worker,items[0]);!errors.Is(err,sql.ErrNoRows) {
		t.Fatalf("stale acknowledgment must fail: %v",err)
	}
	if err=completeOutbox(ctx,worker,reclaimed);err!=nil {t.Fatal(err)}
	if err=retryOutbox(ctx,worker,items[1]);err!=nil {t.Fatal(err)}
	if _,err=claimOutbox(ctx,worker);!errors.Is(err,sql.ErrNoRows) {t.Fatalf("retry should be delayed: %v",err)}
	exec("UPDATE public.firehose_outbox SET next_attempt_at=now() WHERE event_id=$1",items[1].eventID)
	publisher:=&fakeOutboxPublisher{fail:true}
	if worked,err:=deliverOne(ctx,worker,publisher);!worked || err!=nil {t.Fatalf("failed publish not retained: %v",err)}
	var pending int
	if err=owner.QueryRowContext(ctx,"SELECT pending_count FROM public.firehose_outbox_budget").Scan(&pending);err!=nil || pending!=1 {
		t.Fatalf("failed publish changed budget: %d %v",pending,err)
	}
	exec("UPDATE public.firehose_outbox SET next_attempt_at=now() WHERE event_id=$1",items[1].eventID)
	publisher.fail=false
	if worked,err:=deliverOne(ctx,worker,publisher);!worked || err!=nil {t.Fatalf("retry delivery failed: %v",err)}
	var bytes int64
	if err=owner.QueryRowContext(ctx,"SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget").Scan(&pending,&bytes);err!=nil || pending!=0 || bytes!=0 || publisher.calls!=2 {
		t.Fatalf("capacity not reclaimed: count=%d bytes=%d err=%v",pending,bytes,err)
	}
	if err=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.inference_logs WHERE event_id IN ('worker-ci-a','worker-ci-b')").Scan(&count);err!=nil || count!=2 {
		t.Fatalf("primary rows not preserved: %d %v",count,err)
	}
	if _,err=worker.ExecContext(ctx,"SELECT features FROM public.inference_logs LIMIT 1");err==nil {
		t.Fatal("worker can read primary telemetry")
	}
}


type mixedBatchPublisher struct {
	items []outboxDelivery
	failAll bool
	allSuccess bool
}

func (p *mixedBatchPublisher) publishBatch(_ context.Context, items []outboxDelivery) ([]bool,error) {
	p.items=append([]outboxDelivery(nil),items...)
	if p.failAll {return nil,errors.New("simulated ambiguous request")}
	success:=make([]bool,len(items))
	for i,item:=range items {success[i]=p.allSuccess || item.eventID=="batch-ci-a"}
	return success,nil
}

func TestOutboxBatchPostgres(t *testing.T) {
	ownerURL,workerURL:=os.Getenv("TEST_OUTBOX_OWNER_URL"),os.Getenv("TEST_OUTBOX_WORKER_URL")
	if ownerURL=="" && workerURL=="" {t.Skip("requires disposable PostgreSQL integration database")}
	if ownerURL=="" || workerURL=="" {t.Fatal("both disposable database URLs required")}
	ctx,cancel:=context.WithTimeout(context.Background(),40*time.Second)
	defer cancel()
	owner,err:=sql.Open("postgres",ownerURL)
	if err!=nil {t.Fatal(err)}
	defer owner.Close()
	worker,err:=sql.Open("postgres",workerURL)
	if err!=nil {t.Fatal(err)}
	defer worker.Close()
	exec:=func(query string,args ...any) {
		t.Helper()
		if _,err:=owner.ExecContext(ctx,query,args...);err!=nil {t.Fatal(err)}
	}
	var count int
	if err=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox").Scan(&count);err!=nil || count!=0 {t.Fatal("expected empty disposable outbox",count,err)}
	for _,id:=range []string{"batch-ci-a","batch-ci-b","batch-ci-c","batch-ci-d"} {
		exec("INSERT INTO public.inference_logs(model_id,event_id,payload_sha256) VALUES ('ci',$1,'test')",id)
		exec("INSERT INTO public.firehose_outbox(event_id,payload) VALUES ($1,$2)",id,make([]byte,maxFirehoseRecordBytes))
	}
	exec("UPDATE public.firehose_outbox_budget SET pending_count=4,pending_bytes=$1 WHERE singleton",4*maxFirehoseRecordBytes)
	// Four max-size records must be split into a batch of three and one.
	first,err:=claimOutboxBatch(ctx,worker)
	if err!=nil || len(first)!=3 {t.Fatalf("first claim: %d %v",len(first),err)}
	second,err:=claimOutboxBatch(ctx,worker)
	if err!=nil || len(second)!=1 {t.Fatalf("second claim: %d %v",len(second),err)}
	seen:=map[string]bool{}
	for _,item:=range append(first,second...) {
		if seen[item.eventID] {t.Fatal("duplicate lease")}
		seen[item.eventID]=true
	}
	exec("UPDATE public.firehose_outbox SET lease_until=now()-interval '1 second'")
	// Mixed response acknowledges just the successful member.
	p:=&mixedBatchPublisher{}
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("mixed batch failed",err)}
	if len(p.items)!=3 {t.Fatal("expected three members")}
	var pending int
	var bytes int64
	if err=owner.QueryRowContext(ctx,"SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget").Scan(&pending,&bytes);err!=nil || pending!=3 || bytes!=3*maxFirehoseRecordBytes {t.Fatal("incorrect mixed settlement",pending,bytes,err)}
	if err=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox WHERE event_id='batch-ci-a'").Scan(&count);err!=nil || count!=0 {t.Fatal("successful row retained",err)}
	exec("UPDATE public.firehose_outbox SET next_attempt_at=now()")
	p.failAll=true
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("ambiguous batch not rescheduled",err)}
	if err=owner.QueryRowContext(ctx,"SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget").Scan(&pending,&bytes);err!=nil || pending!=3 || bytes!=3*maxFirehoseRecordBytes {t.Fatal("ambiguous result removed rows",err)}
	if err=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox WHERE lease_token IS NULL AND next_attempt_at>now()").Scan(&count);err!=nil || count!=3 {t.Fatal("retry schedule missing",count,err)}
	exec("UPDATE public.firehose_outbox SET next_attempt_at=now()")
	p.failAll=false
	p.allSuccess=true
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("batch cleanup delivery failed",err)}
	if err=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.firehose_outbox").Scan(&count);err!=nil || count!=0 {t.Fatal("batch not drained",count,err)}

}
