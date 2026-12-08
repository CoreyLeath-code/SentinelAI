package main

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"strings"
)

const (
	maxOutboxRecords = 10000
	maxOutboxBytes = 256 * 1024 * 1024
)

var errOutboxFull = errors.New("outbox capacity exhausted")

// Capture mode is a staging feature. Delivery is implemented separately.
func configuredOutboxCapture() (bool, error) {
	value := strings.ToLower(strings.TrimSpace(os.Getenv("FIREHOSE_OUTBOX_CAPTURE")))
	switch value {
	case "", "false":
		return false, nil
	case "true":
		if strings.EqualFold(strings.TrimSpace(os.Getenv("FIREHOSE_ENABLED")), "true") {
			return false, errors.New("durable capture and memory mirror are mutually exclusive")
		}
		return true, nil
	default:
		return false, errors.New("invalid FIREHOSE_OUTBOX_CAPTURE value")
	}
}

// Reserve capacity and write the payload in the same transaction as the primary
// event. The singleton update serializes competing reservations across replicas.
func captureOutbox(ctx context.Context, tx *sql.Tx, eventID string, payload []byte) error {
	if len(payload) == 0 || len(payload) > maxFirehoseRecordBytes {
		return errors.New("outbox payload outside record limit")
	}
	result, err := tx.ExecContext(ctx, `
		UPDATE public.firehose_outbox_budget
		SET pending_count = pending_count + 1, pending_bytes = pending_bytes + $1::bigint
		WHERE singleton AND pending_count < $2::integer AND pending_bytes + $1::bigint <= $3::bigint`,
		len(payload), maxOutboxRecords, maxOutboxBytes)
	if err != nil {
		return err
	}
	count, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if count != 1 {
		return errOutboxFull
	}
	_, err = tx.ExecContext(ctx, "INSERT INTO public.firehose_outbox (event_id,payload) VALUES ($1,$2)", eventID, payload)
	return err
}
