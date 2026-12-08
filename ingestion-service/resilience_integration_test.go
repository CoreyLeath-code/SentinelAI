package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/firehose"
	"github.com/aws/aws-sdk-go-v2/service/firehose/types"
)

type resilienceFirehose struct {
	calls int
	accepted map[string]int
}

func (f *resilienceFirehose) PutRecordBatch(_ context.Context,input *firehose.PutRecordBatchInput,_ ...func(*firehose.Options))(*firehose.PutRecordBatchOutput,error) {
	f.calls++
	if f.calls==1 {return nil,errors.New("simulated request-level throttling")}
	result:=&firehose.PutRecordBatchOutput{FailedPutCount:aws.Int32(0)}
	for i,record:=range input.Records {
		var entry InferenceLog
		if err:=json.Unmarshal(record.Data,&entry);err!=nil {return nil,err}
		if f.calls==2 && i%2==0 {
			result.RequestResponses=append(result.RequestResponses,types.PutRecordBatchResponseEntry{ErrorCode:aws.String("ServiceUnavailableException")})
			(*result.FailedPutCount)++
		} else {
			f.accepted[entry.EventID]++
			result.RequestResponses=append(result.RequestResponses,types.PutRecordBatchResponseEntry{RecordId:aws.String("simulated-accepted")})
		}
	}
	return result,nil
}

func TestIntegratedIngestionResilience(t *testing.T) {
	if os.Getenv("TEST_INTEGRATED_RESILIENCE")!="true" {t.Skip("requires disposable HTTP drill fixture")}
	ctx,cancel:=context.WithTimeout(context.Background(),60*time.Second)
	defer cancel()
	open:=func(key string)*sql.DB {
		t.Helper()
		dsn:=os.Getenv(key)
		if dsn=="" {t.Fatal("missing disposable database URL")}
		db,err:=sql.Open("postgres",dsn)
		if err!=nil {t.Fatal(err)}
		t.Cleanup(func(){db.Close()})
		return db
	}
	owner,worker:=open("TEST_OUTBOX_OWNER_URL"),open("TEST_OUTBOX_WORKER_URL")
	expected:=map[string]bool{"resilience-ci-outage":true}
	for i:=0;i<24;i++ {expected[fmt.Sprintf("resilience-ci-%03d",i)]=true}
	assertState:=func(want int) {
		t.Helper()
		var count,primary int
		var consistent bool
		if err:=owner.QueryRowContext(ctx,"SELECT queued_records,ledger_consistent FROM public.firehose_outbox_health()").Scan(&count,&consistent);err!=nil || count!=want || !consistent {t.Fatal("queue/ledger mismatch",count,consistent,err)}
		if err:=owner.QueryRowContext(ctx,"SELECT count(*) FROM public.inference_logs").Scan(&primary);err!=nil || primary!=25 {t.Fatal("primary records changed",primary,err)}
	}
	assertState(25)
	// Simulate a worker dying immediately after claiming HTTP-originated rows.
	stale,err:=claimOutboxBatch(ctx,worker)
	if err!=nil || len(stale)!=25 {t.Fatal("initial worker claim",len(stale),err)}
	if next,err:=claimOutboxBatch(ctx,worker);err!=nil || len(next)!=0 {t.Fatal("lease did not exclude competing claim",err)}
	if _,err:=owner.ExecContext(ctx,"UPDATE public.firehose_outbox SET lease_until=now()-interval '1 second'");err!=nil {t.Fatal(err)}
	if err:=completeOutbox(ctx,worker,stale[0]);!errors.Is(err,sql.ErrNoRows) {t.Fatal("expired acknowledgment accepted",err)}
	api:=&resilienceFirehose{accepted:map[string]int{}}
	p:=&outboxBatchPublisher{client:api,streamName:"ci-fake-stream"}
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("throttle recovery failed",err)}
	assertState(25)
	// Wait for the real two-second backoff, then inject a partial failure.
	time.Sleep(3*time.Second)
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("partial settlement failed",err)}
	assertState(13)
	time.Sleep(5*time.Second)
	if worked,err:=deliverBatch(ctx,worker,p);!worked || err!=nil {t.Fatal("retry settlement failed",err)}
	assertState(0)
	if len(api.accepted)!=len(expected) || api.calls!=3 {t.Fatal("incorrect simulated delivery coverage",len(api.accepted),api.calls)}
	for id:=range expected {if api.accepted[id]!=1 {t.Fatal("missing or duplicate simulated accepted event",id)}}
	t.Log("25 unique HTTP-originated events preserved; simulated delivery drained all 25; ledger reconciled")
}
