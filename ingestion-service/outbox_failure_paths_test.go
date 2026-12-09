package main

import (
	"context"
	"testing"
)

func TestOutboxOperatorInvalidInput(t *testing.T) {
	ctx := context.Background()
	t.Setenv("OUTBOX_OPERATOR_DATABASE_URL", "")
	if err := runOutboxReplay(ctx, "valid-id"); err == nil {
		t.Fatal("replay accepted missing database configuration")
	}
	if err := runOutboxDiscard(ctx, "valid-id"); err == nil {
		t.Fatal("discard accepted missing database configuration")
	}
	t.Setenv("OUTBOX_OPERATOR_DATABASE_URL", "postgres://127.0.0.1:1/unavailable")
	if err := runOutboxReplay(ctx, "invalid id"); err == nil {
		t.Fatal("replay accepted invalid identity")
	}
	if err := runOutboxDiscard(ctx, "invalid id"); err == nil {
		t.Fatal("discard accepted invalid identity")
	}
	// Invalid input must fail before any database access.
	if ok, err := replayOutboxEvent(ctx, nil, "invalid id"); ok || err == nil {
		t.Fatal("invalid replay identity accepted")
	}
	if ok, err := discardExpiredOutboxEvent(ctx, nil, "invalid id"); ok || err == nil {
		t.Fatal("invalid discard identity accepted")
	}
}

func TestOutboxWorkerMissingConfiguration(t *testing.T) {
	ctx := context.Background()
	t.Setenv("OUTBOX_WORKER_DATABASE_URL", "")
	t.Setenv("FIREHOSE_DELIVERY_STREAM", "fixture-stream")
	if err := runOutboxWorker(ctx); err == nil {
		t.Fatal("worker accepted missing database URL")
	}
	t.Setenv("OUTBOX_WORKER_DATABASE_URL", "postgres://127.0.0.1:1/unavailable")
	t.Setenv("FIREHOSE_DELIVERY_STREAM", " ")
	if err := runOutboxWorker(ctx); err == nil {
		t.Fatal("worker accepted missing stream")
	}
}

func TestOutboxLoopAlreadyCanceled(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	runOutboxLoop(ctx, nil, nil)
}
