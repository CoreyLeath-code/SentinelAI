package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func TestIngestionTransactionsPostgres(t *testing.T) {
	if os.Getenv("TEST_INGESTION_TRANSACTIONS") != "true" {
		t.Skip("requires explicitly isolated PostgreSQL fixture")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 40*time.Second)
	defer cancel()
	open := func(key string) *sql.DB {
		t.Helper()
		dsn := os.Getenv(key)
		if dsn == "" {
			t.Fatal("missing disposable database configuration")
		}
		conn, err := sql.Open("postgres", dsn)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { conn.Close() })
		if err := conn.PingContext(ctx); err != nil {
			t.Fatal(err)
		}
		return conn
	}
	owner := open("TEST_OUTBOX_OWNER_URL")
	ingestion := open("TEST_INGESTION_DATABASE_URL")
	worker := open("TEST_OUTBOX_WORKER_URL")
	var role string
	if err := ingestion.QueryRowContext(ctx, "SELECT current_user").Scan(&role); err != nil || role != "sentinel_ingestion" {
		t.Fatal("expected restricted ingestion role", role, err)
	}
	var pending int
	var bytes int64
	if err := owner.QueryRowContext(ctx, "SELECT pending_count,pending_bytes FROM public.firehose_outbox_budget WHERE singleton").Scan(&pending, &bytes); err != nil || pending != 0 || bytes != 0 {
		t.Fatal("expected empty disposable ledger", pending, bytes, err)
	}
	var queued int
	if err := owner.QueryRowContext(ctx, "SELECT count(*) FROM public.firehose_outbox").Scan(&queued); err != nil || queued != 0 {
		t.Fatal("expected empty disposable queue", queued, err)
	}
	previousDB, previousCapture, previousMirror, previousDraining := db, outboxCapture, firehoseMirror, draining.Load()
	defer func() {
		db, outboxCapture, firehoseMirror = previousDB, previousCapture, previousMirror
		draining.Store(previousDraining)
	}()
	db, outboxCapture, firehoseMirror = ingestion, false, nil
	draining.Store(false)
	t.Setenv("WAREHOUSE_MODE", "postgres")
	t.Setenv("INGESTION_AUTH_MODE", "required")
	token := os.Getenv("INGESTION_BEARER_TOKEN")
	if len(token) < 32 {
		t.Fatal("missing isolated ingestion token")
	}
	mux := newMux()
	request := func(method, path, body string, want int) *httptest.ResponseRecorder {
		t.Helper()
		req := httptest.NewRequest(method, path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		if w.Code != want {
			t.Fatalf("%s %s: status %d want %d: %s", method, path, w.Code, want, w.Body.String())
		}
		return w
	}
	payload := func(id, model string) string {
		raw, err := json.Marshal(InferenceLog{EventID: id, ModelID: model, LatencyMs: 3})
		if err != nil {
			t.Fatal(err)
		}
		return string(raw)
	}
	checkCount := func(query, id string, want int) {
		t.Helper()
		var count int
		if err := owner.QueryRowContext(ctx, query, id).Scan(&count); err != nil || count != want {
			t.Fatal("unexpected persisted row count", id, count, want, err)
		}
	}
	checkLedger := func(want int) {
		t.Helper()
		var count int
		var consistent bool
		if err := owner.QueryRowContext(ctx, "SELECT queued_records,ledger_consistent FROM public.firehose_outbox_health()").Scan(&count, &consistent); err != nil || count != want || !consistent {
			t.Fatal("queue ledger mismatch", count, consistent, err)
		}
	}
	const primary = "SELECT count(*) FROM public.inference_logs WHERE event_id=$1"
	const queue = "SELECT count(*) FROM public.firehose_outbox WHERE event_id=$1"
	request(http.MethodGet, "/ready", "", 200)
	request(http.MethodGet, "/log", "", 405)
	draining.Store(true)
	request(http.MethodGet, "/ready", "", 503)
	request(http.MethodPost, "/log", payload("txn-ci-drain", "ci"), 503)
	draining.Store(false)
	checkCount(primary, "txn-ci-drain", 0)
	// Primary-only writes and idempotent retry must not reserve outbox capacity.
	request(http.MethodPost, "/log", payload("txn-ci-primary", "ci"), 202)
	request(http.MethodPost, "/log", payload("txn-ci-primary", "ci"), 202)
	request(http.MethodPost, "/log", payload("txn-ci-primary", "different"), 409)
	checkCount(primary, "txn-ci-primary", 1)
	checkCount(queue, "txn-ci-primary", 0)
	// Generated IDs are returned and stored.
	w := request(http.MethodPost, "/log", payload("", "ci"), 202)
	var ack map[string]string
	if err := json.Unmarshal(w.Body.Bytes(), &ack); err != nil || !validEventID(ack["event_id"]) || ack["status"] != "accepted" {
		t.Fatal("invalid generated identity acknowledgment", err)
	}
	checkCount(primary, ack["event_id"], 1)

	outboxCapture = true
	request(http.MethodGet, "/ready", "", 200)
	request(http.MethodPost, "/log", payload("txn-ci-capture", "ci"), 202)
	request(http.MethodPost, "/log", payload("txn-ci-capture", "ci"), 202)
	request(http.MethodPost, "/log", payload("txn-ci-capture", "different"), 409)
	checkCount(primary, "txn-ci-capture", 1)
	checkCount(queue, "txn-ci-capture", 1)
	checkLedger(1)
	collector := &outboxHealthCollector{database: ingestion, enabled: true}
	collector.refresh(ctx)
	if snapshot := collector.snapshot.Load(); snapshot == nil || snapshot.records != 1 || !snapshot.consistent {
		t.Fatal("restricted-role health snapshot missing or inconsistent")
	}
	// Simulate an exhausted capacity ledger only in the disposable fixture.
	if _, err := owner.ExecContext(ctx, "UPDATE public.firehose_outbox_budget SET pending_count=$1 WHERE singleton", maxOutboxRecords); err != nil {
		t.Fatal(err)
	}
	func() {
		defer func() {
			if _, err := owner.ExecContext(ctx, "UPDATE public.firehose_outbox_budget SET pending_count=1 WHERE singleton"); err != nil {
				t.Fatal(err)
			}
		}()
		request(http.MethodPost, "/log", payload("txn-ci-full", "ci"), 503)
		checkCount(primary, "txn-ci-full", 0)
		checkCount(queue, "txn-ci-full", 0)
	}()
	checkLedger(1)
	publisher := &fakeOutboxPublisher{}
	if worked, err := deliverOne(ctx, worker, publisher); !worked || err != nil {
		t.Fatal("captured event not drained", err)
	}
	checkLedger(0)
	checkCount(primary, "txn-ci-capture", 1)
	// A closed connection pool must fail readiness and both write modes.
	if err := ingestion.Close(); err != nil {
		t.Fatal(err)
	}
	collector.refresh(ctx)
	if collector.snapshot.Load() != nil {
		t.Fatal("failed health query retained old data")
	}
	request(http.MethodGet, "/ready", "", 503)
	request(http.MethodPost, "/log", payload("txn-ci-closed-capture", "ci"), 503)
	outboxCapture = false
	request(http.MethodPost, "/log", payload("txn-ci-closed-primary", "ci"), 503)
	checkCount(primary, "txn-ci-closed-capture", 0)
	checkCount(primary, "txn-ci-closed-primary", 0)
}
