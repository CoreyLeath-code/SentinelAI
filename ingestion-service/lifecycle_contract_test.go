package main

import (
	"bytes"
	"context"
	"database/sql"
	"errors"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func TestServerShutdownAndBindFailure(t *testing.T) {
	previous := draining.Load()
	defer draining.Store(previous)
	t.Run("canceled lifecycle drains mirror", func(t *testing.T) {
		draining.Store(false)
		client := &drainClient{}
		mirror := startFirehoseDispatcher(&firehosePublisher{client: client, streamName: "fixture"}, 4)
		mirror.enqueue(InferenceLog{ModelID: "fixture"})
		ctx, cancel := context.WithCancel(context.Background())
		cancel()
		server := &http.Server{Addr: "127.0.0.1:0", Handler: newMux()}
		if err := serveUntilShutdown(ctx, server, mirror); err != nil {
			t.Fatal(err)
		}
		if !draining.Load() || client.count.Load() != 1 {
			t.Fatal("shutdown did not drain the mirror")
		}
	})
	t.Run("occupied listener returns error", func(t *testing.T) {
		draining.Store(false)
		listener, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		defer listener.Close()
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		server := &http.Server{Addr: listener.Addr().String(), Handler: newMux()}
		if err := serveUntilShutdown(ctx, server, nil); err == nil {
			t.Fatal("occupied address was accepted")
		}
		if !draining.Load() {
			t.Fatal("failed startup did not mark service draining")
		}
	})
}

func TestOperationResponseAndEmptyCompletion(t *testing.T) {
	recorder := httptest.NewRecorder()
	wrapped := &operationResponse{ResponseWriter: recorder}
	if wrapped.Unwrap() != recorder {
		t.Fatal("response writer identity changed")
	}
	wrapped.WriteHeader(http.StatusAccepted)
	wrapped.WriteHeader(http.StatusBadRequest)
	if recorder.Code != http.StatusAccepted {
		t.Fatal("duplicate status overwrote original")
	}
	var logs bytes.Buffer
	logger := slog.New(slog.NewJSONHandler(&logs, nil))
	handler := withOperationLog(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {}), logger)
	handler.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodPost, "/log", nil))
	if !strings.Contains(logs.String(), `"status":200`) || !strings.Contains(logs.String(), `"completed":true`) {
		t.Fatal("empty handler completion not recorded")
	}
}

func TestOutboxLifecyclePostgres(t *testing.T) {
	if os.Getenv("TEST_INGESTION_TRANSACTIONS") != "true" {
		t.Skip("requires isolated PostgreSQL fixture")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	open := func(key string) *sql.DB {
		t.Helper()
		dsn := os.Getenv(key)
		if dsn == "" {
			t.Fatal("missing fixture configuration")
		}
		conn, err := sql.Open("postgres", dsn)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { conn.Close() })
		return conn
	}
	owner := open("TEST_OUTBOX_OWNER_URL")
	worker := open("TEST_OUTBOX_WORKER_URL")
	var count int
	if err := owner.QueryRowContext(ctx, "SELECT count(*) FROM public.firehose_outbox").Scan(&count); err != nil || count != 0 {
		t.Fatal("expected empty isolated outbox", count, err)
	}
	t.Setenv("OUTBOX_OPERATOR_DATABASE_URL", os.Getenv("TEST_OUTBOX_OPERATOR_URL"))
	if err := runOutboxReplay(ctx, "lifecycle-ci-missing"); err == nil {
		t.Fatal("missing dead letter replay succeeded")
	}
	if err := runOutboxDiscard(ctx, "lifecycle-ci-missing"); err == nil {
		t.Fatal("missing dead letter discard succeeded")
	}
	if err := deadLetterOutbox(ctx, worker, outboxDelivery{eventID: "lifecycle-ci-missing", token: "missing", attempts: maxOutboxAttempts}); err == nil {
		t.Fatal("missing lease quarantined")
	}
	if worked, err := deliverOne(ctx, worker, &fakeOutboxPublisher{}); worked || err != nil {
		t.Fatal("empty queue unexpectedly delivered", err)
	}
	t.Setenv("OUTBOX_WORKER_DATABASE_URL", os.Getenv("TEST_OUTBOX_WORKER_URL"))
	t.Setenv("FIREHOSE_DELIVERY_STREAM", "fixture-only")
	// A canceled context fails the startup database query, before AWS configuration.
	stopped, stop := context.WithCancel(ctx)
	stop()
	if err := runOutboxWorker(stopped); err == nil {
		t.Fatal("canceled startup accepted")
	}
	// The real loop polls an empty isolated queue; the publisher is a local fake.
	loopCtx, stopLoop := context.WithTimeout(ctx, 150*time.Millisecond)
	defer stopLoop()
	runOutboxLoop(loopCtx, worker, &mixedBatchPublisher{})
	if !errors.Is(loopCtx.Err(), context.DeadlineExceeded) {
		t.Fatal("loop did not observe cancellation")
	}
	collector := &outboxHealthCollector{database: worker, enabled: false}
	collector.run(ctx)
	collector = &outboxHealthCollector{database: owner, enabled: true}
	collector.run(stopped)
}
