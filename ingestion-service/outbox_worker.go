package main

import (
	"context"
	"database/sql"
	"errors"
	"log"
	"os"
	"strings"
	"time"

	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/firehose"
)

const maxOutboxAttempts = 10

type outboxDelivery struct {
	eventID string
	payload []byte
	token string
	attempts int
}

type outboxPublisher interface {
	publishBytes(context.Context, []byte) error
}

func retryDelay(attempts int) time.Duration {
	if attempts < 1 {
		attempts = 1
	}
	if attempts > 9 {
		attempts = 9
	}
	return time.Duration(1 << (attempts - 1)) * time.Second
}

// Claim one record in a short atomic statement. The database clock governs
// lease expiry, and no database transaction remains open during AWS delivery.
func claimOutbox(ctx context.Context, database *sql.DB) (outboxDelivery, error) {
	var item outboxDelivery
	token, err := generatedEventID()
	if err != nil {
		return item, err
	}
	item.token = token
	err = database.QueryRowContext(ctx, `
		WITH candidate AS (
			SELECT event_id FROM public.firehose_outbox
			WHERE dead_lettered_at IS NULL AND attempts < $2::integer AND next_attempt_at <= now() AND (lease_until IS NULL OR lease_until <= now())
			ORDER BY next_attempt_at, created_at, event_id
			FOR UPDATE SKIP LOCKED LIMIT 1
		)
		UPDATE public.firehose_outbox AS o
		SET lease_token=$1, lease_until=now()+interval '60 seconds',
		    attempts=least(o.attempts, 999999)+1
		FROM candidate WHERE o.event_id=candidate.event_id
		RETURNING o.event_id,o.payload,o.attempts`, token,maxOutboxAttempts).Scan(&item.eventID,&item.payload,&item.attempts)
	return item, err
}

func retryOutbox(ctx context.Context, database *sql.DB, item outboxDelivery) error {
	if item.attempts >= maxOutboxAttempts {
		return deadLetterOutbox(ctx, database, item)
	}
	result, err := database.ExecContext(ctx, `
		UPDATE public.firehose_outbox
		SET lease_token=NULL,lease_until=NULL,next_attempt_at=now()+($3::integer * interval '1 second')
		WHERE event_id=$1 AND lease_token=$2 AND lease_until>now() AND dead_lettered_at IS NULL`,
		item.eventID,item.token,int(retryDelay(item.attempts)/time.Second))
	if err != nil {
		return err
	}
	n, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if n != 1 {
		return errors.New("outbox lease lost")
	}
	return nil
}

// Acknowledge and reclaim capacity atomically. A stale worker cannot remove
// a record owned by another worker. If commit fails the record remains replayable
// (an ambiguous commit or AWS response can cause downstream duplicates).
func completeOutbox(ctx context.Context, database *sql.DB, item outboxDelivery) error {
	tx, err := database.BeginTx(ctx,nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var size int64
	err=tx.QueryRowContext(ctx,`
		DELETE FROM public.firehose_outbox
		WHERE event_id=$1 AND lease_token=$2 AND lease_until>now() AND dead_lettered_at IS NULL
		RETURNING octet_length(payload)`,item.eventID,item.token).Scan(&size)
	if err != nil {
		return err
	}
	result,err:=tx.ExecContext(ctx,`
		UPDATE public.firehose_outbox_budget
		SET pending_count=pending_count-1,pending_bytes=pending_bytes-$1::bigint
		WHERE singleton AND pending_count>0 AND pending_bytes >= $1::bigint`,size)
	if err != nil {
		return err
	}
	n,err:=result.RowsAffected()
	if err != nil {
		return err
	}
	if n!=1 {
		return errors.New("outbox capacity ledger inconsistent")
	}
	return tx.Commit()
}

func deliverOne(ctx context.Context,database *sql.DB,publisher outboxPublisher) (bool,error) {
	claimCtx,cancel:=context.WithTimeout(ctx,5*time.Second)
	item,err:=claimOutbox(claimCtx,database)
	cancel()
	if errors.Is(err,sql.ErrNoRows) {
		return false,nil
	}
	if err!=nil {
		return false,err
	}
	sendCtx,cancel:=context.WithTimeout(ctx,firehosePublishTimeout)
	err=publisher.publishBytes(sendCtx,item.payload)
	cancel()
	// Allow a short acknowledgment even when a termination signal cancels
	// the publish. If this fails, lease expiry allows another worker to retry.
	finishCtx,finishCancel:=context.WithTimeout(context.Background(),5*time.Second)
	defer finishCancel()
	if err!=nil {
		log.Print("outbox delivery failed; scheduling retry")
		return true,retryOutbox(finishCtx,database,item)
	}
	return true,completeOutbox(finishCtx,database,item)
}

func runOutboxLoop(ctx context.Context,database *sql.DB,publisher batchPublisher) {
	for ctx.Err()==nil {
		worked,err:=deliverBatch(ctx,database,publisher)
		if err!=nil {
			log.Print("outbox database operation failed; retrying after poll interval")
		}
		if worked && err==nil {
			continue
		}
		timer:=time.NewTimer(time.Second)
		select {
		case <-ctx.Done():
		case <-timer.C:
		}
		timer.Stop()
	}
}

func runOutboxWorker(ctx context.Context) error {
	dsn:=os.Getenv("OUTBOX_WORKER_DATABASE_URL")
	stream:=strings.TrimSpace(os.Getenv("FIREHOSE_DELIVERY_STREAM"))
	if dsn=="" || stream=="" {
		return errors.New("worker database URL and stream required")
	}
	database,err:=sql.Open("postgres",dsn)
	if err!=nil {
		return err
	}
	defer database.Close()
	database.SetMaxOpenConns(4)
	database.SetMaxIdleConns(2)
	startCtx,cancel:=context.WithTimeout(ctx,10*time.Second)
	defer cancel()
	rows,err:=database.QueryContext(startCtx,"SELECT event_id,lease_token,next_attempt_at,dead_lettered_at FROM public.firehose_outbox LIMIT 0")
	if err!=nil {
		return err
	}
	if err=rows.Close();err!=nil {
		return err
	}
	region:=strings.TrimSpace(os.Getenv("AWS_REGION"))
	if region=="" {
		region="us-east-1"
	}
	cfg,err:=config.LoadDefaultConfig(startCtx,config.WithRegion(region))
	if err!=nil {
		return err
	}
	log.Print("durable Firehose outbox worker started")
	runOutboxLoop(ctx,database,&outboxBatchPublisher{client:firehose.NewFromConfig(cfg),streamName:stream})
	log.Print("durable Firehose outbox worker stopped")
	return nil
}
