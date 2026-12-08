package main

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"time"
)

// Quarantine retains the payload and its existing capacity reservation.
// An expired or replaced lease cannot be used to change the record.
func deadLetterOutbox(ctx context.Context, database *sql.DB, item outboxDelivery) error {
	result, err := database.ExecContext(ctx, `
		UPDATE public.firehose_outbox
		SET dead_lettered_at=now(),lease_token=NULL,lease_until=NULL
		WHERE event_id=$1 AND lease_token=$2 AND lease_until>now()
		  AND dead_lettered_at IS NULL AND attempts >= $3::integer`,
		item.eventID, item.token, maxOutboxAttempts)
	if err != nil {return err}
	n, err := result.RowsAffected()
	if err != nil {return err}
	if n != 1 {return errors.New("outbox lease lost")}
	return nil
}

// A crash on the final claimed attempt must not leave the record stuck forever.
// Limit maintenance work per poll and respect concurrent leases.
func quarantineExhausted(ctx context.Context, database *sql.DB) error {
	_, err := database.ExecContext(ctx, `
		WITH exhausted AS (
			SELECT event_id FROM public.firehose_outbox
			WHERE dead_lettered_at IS NULL AND attempts >= $1::integer
			  AND (lease_until IS NULL OR lease_until <= now())
			ORDER BY created_at,event_id FOR UPDATE SKIP LOCKED LIMIT 100
		)
		UPDATE public.firehose_outbox AS o
		SET dead_lettered_at=now(),lease_token=NULL,lease_until=NULL
		FROM exhausted WHERE o.event_id=exhausted.event_id`, maxOutboxAttempts)
	return err
}

func replayOutboxEvent(ctx context.Context, database *sql.DB, eventID string) (bool,error) {
	if !validEventID(eventID) {return false,errors.New("invalid event identity")}
	var replayed bool
	err := database.QueryRowContext(ctx,"SELECT public.replay_firehose_event($1)",eventID).Scan(&replayed)
	return replayed,err
}

func runOutboxReplay(ctx context.Context, eventID string) error {
	dsn := os.Getenv("OUTBOX_OPERATOR_DATABASE_URL")
	if dsn == "" {return errors.New("operator database URL required")}
	if !validEventID(eventID) {return errors.New("invalid event identity")}
	database,err := sql.Open("postgres",dsn)
	if err != nil {return err}
	defer database.Close()
	ctx,cancel := context.WithTimeout(ctx,10*time.Second)
	defer cancel()
	replayed,err := replayOutboxEvent(ctx,database,eventID)
	if err != nil {return err}
	if !replayed {return errors.New("no matching dead letter")}
	return nil
}


func discardExpiredOutboxEvent(ctx context.Context, database *sql.DB, eventID string) (bool,error) {
	if !validEventID(eventID) {return false,errors.New("invalid event identity")}
	var discarded bool
	err:=database.QueryRowContext(ctx,"SELECT public.discard_expired_firehose_event($1)",eventID).Scan(&discarded)
	return discarded,err
}

func runOutboxDiscard(ctx context.Context,eventID string) error {
	dsn:=os.Getenv("OUTBOX_OPERATOR_DATABASE_URL")
	if dsn=="" || !validEventID(eventID) {return errors.New("operator database URL and valid event identity required")}
	database,err:=sql.Open("postgres",dsn)
	if err!=nil {return err}
	defer database.Close()
	ctx,cancel:=context.WithTimeout(ctx,10*time.Second)
	defer cancel()
	discarded,err:=discardExpiredOutboxEvent(ctx,database,eventID)
	if err!=nil {return err}
	if !discarded {return errors.New("no matching expired dead letter")}
	return nil
}
