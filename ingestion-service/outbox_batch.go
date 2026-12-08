package main

import (
	"context"
	"database/sql"
	"errors"
	"log"
	"time"

	"github.com/aws/aws-sdk-go-v2/service/firehose"
	"github.com/aws/aws-sdk-go-v2/service/firehose/types"
)

const (
	outboxBatchRecords = 100
	// Conservative raw byte limit, leaving room for base64/JSON overhead.
	outboxBatchBytes = 3 * 1024 * 1024
)

type batchFirehoseAPI interface {
	PutRecordBatch(context.Context, *firehose.PutRecordBatchInput, ...func(*firehose.Options)) (*firehose.PutRecordBatchOutput, error)
}

type outboxBatchPublisher struct {
	client batchFirehoseAPI
	streamName string
}

// A malformed or ambiguous response never authorizes any deletions.
func (p *outboxBatchPublisher) publishBatch(ctx context.Context, items []outboxDelivery) ([]bool,error) {
	if len(items)==0 || len(items)>outboxBatchRecords {
		return nil,errors.New("invalid batch record count")
	}
	records:=make([]types.Record,0,len(items))
	total:=0
	for _,item:=range items {
		size:=len(item.payload)
		if size==0 || size>maxFirehoseRecordBytes || total+size>outboxBatchBytes {
			return nil,errors.New("invalid batch byte count")
		}
		total+=size
		records=append(records,types.Record{Data:item.payload})
	}
	response,err:=p.client.PutRecordBatch(ctx,&firehose.PutRecordBatchInput{
		DeliveryStreamName:&p.streamName,Records:records,
	})
	if err!=nil {
		return nil,err
	}
	if response==nil || len(response.RequestResponses)!=len(items) {
		return nil,errors.New("unexpected batch response count")
	}
	success:=make([]bool,len(items))
	failed:=0
	for i,record:=range response.RequestResponses {
		if record.ErrorCode!=nil && *record.ErrorCode!="" {
			failed++
			continue
		}
		if record.RecordId==nil || *record.RecordId=="" || (record.ErrorMessage!=nil && *record.ErrorMessage!="") {
			return nil,errors.New("ambiguous batch response")
		}
		success[i]=true
	}
	if response.FailedPutCount==nil || int(*response.FailedPutCount)!=failed {
		return nil,errors.New("inconsistent batch failure count")
	}
	return success,nil
}

// Lock a bounded candidate set, then lease only the prefix fitting the byte
// budget. The candidate locks are released before calling AWS.
func claimOutboxBatch(ctx context.Context,database *sql.DB) ([]outboxDelivery,error) {
	token,err:=generatedEventID()
	if err!=nil {return nil,err}
	rows,err:=database.QueryContext(ctx,`
		WITH candidates AS MATERIALIZED (
			SELECT event_id, octet_length(payload) AS bytes, next_attempt_at, created_at
			FROM public.firehose_outbox
			WHERE dead_lettered_at IS NULL AND attempts < $4::integer AND next_attempt_at<=now() AND (lease_until IS NULL OR lease_until<=now())
			ORDER BY next_attempt_at,created_at,event_id
			FOR UPDATE SKIP LOCKED LIMIT $2::integer
		), sized AS (
			SELECT event_id,sum(bytes) OVER (ORDER BY next_attempt_at,created_at,event_id) AS running_bytes
			FROM candidates
		)
		UPDATE public.firehose_outbox AS o
		SET lease_token=$1,lease_until=now()+interval '60 seconds',
		    attempts=least(o.attempts,999999)+1
		FROM sized WHERE o.event_id=sized.event_id AND sized.running_bytes <= $3::bigint
		RETURNING o.event_id,o.payload,o.attempts`,token,outboxBatchRecords,outboxBatchBytes,maxOutboxAttempts)
	if err!=nil {return nil,err}
	defer rows.Close()
	items:=make([]outboxDelivery,0,outboxBatchRecords)
	for rows.Next() {
		item:=outboxDelivery{token:token}
		if err:=rows.Scan(&item.eventID,&item.payload,&item.attempts);err!=nil {return nil,err}
		items=append(items,item)
	}
	if err:=rows.Err();err!=nil {return nil,err}
	return items,nil
}

type batchPublisher interface {
	publishBatch(context.Context,[]outboxDelivery)([]bool,error)
}

// Finalize each record independently, under a shared time budget. Expired or
// unfinalized leases remain replayable. No success is assumed on request error.
func deliverBatch(ctx context.Context,database *sql.DB,publisher batchPublisher)(bool,error) {
	claimCtx,cancel:=context.WithTimeout(ctx,5*time.Second)
	if err:=quarantineExhausted(claimCtx,database);err!=nil {
		cancel()
		return false,err
	}
	items,err:=claimOutboxBatch(claimCtx,database)
	cancel()
	if err!=nil || len(items)==0 {return false,err}
	sendCtx,cancel:=context.WithTimeout(ctx,firehosePublishTimeout)
	success,publishErr:=publisher.publishBatch(sendCtx,items)
	cancel()
	if publishErr!=nil || len(success)!=len(items) {
		success=make([]bool,len(items))
		log.Print("outbox batch response unavailable or inconsistent; retrying all members")
	}
	finishCtx,finishCancel:=context.WithTimeout(context.Background(),10*time.Second)
	defer finishCancel()
	var result error
	acknowledged,rescheduled,deadLettered:=0,0,0
	for i,item:=range items {
		if finishCtx.Err()!=nil {
			return true,errors.Join(result,finishCtx.Err())
		}
		if success[i] {
			err=completeOutbox(finishCtx,database,item)
		} else {
			err=retryOutbox(finishCtx,database,item)
		}
		if err!=nil {
			result=errors.Join(result,err)
		} else if success[i] {
			acknowledged++
		} else if item.attempts>=maxOutboxAttempts {
			deadLettered++
		} else {
			rescheduled++
		}
	}
	log.Printf("outbox batch settlement: claimed=%d acknowledged=%d rescheduled=%d dead_lettered=%d",len(items),acknowledged,rescheduled,deadLettered)
	return true,result
}
