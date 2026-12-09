package main

import (
	"context"
	"net"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"
)

func TestIngestionStartupValidation(t *testing.T) {
	previous := outboxCapture
	defer func() { outboxCapture = previous }()
	t.Setenv("OUTBOX_OPERATOR_DATABASE_URL", "")
	t.Setenv("OUTBOX_WORKER_DATABASE_URL", "")
	t.Setenv("FIREHOSE_DELIVERY_STREAM", "")
	t.Setenv("FIREHOSE_ENABLED", "false")
	t.Setenv("FIREHOSE_OUTBOX_CAPTURE", "false")
	t.Setenv("WAREHOUSE_MODE", "postgres")
	t.Setenv("DATABASE_URL", "")
	cases := []struct {
		args []string
		want string
	}{
		{[]string{"unknown"}, "unknown command"},
		{[]string{"outbox-worker", "extra"}, "unknown command"},
		{[]string{"outbox-worker"}, "outbox worker startup failed"},
		{[]string{"outbox-replay"}, "usage:"},
		{[]string{"outbox-replay", "fixture"}, "outbox replay failed"},
		{[]string{"outbox-discard", "fixture"}, "usage:"},
		{[]string{"outbox-discard", "fixture", "--wrong"}, "usage:"},
		{[]string{"outbox-discard", "fixture", "--confirm"}, "outbox discard failed"},
		{nil, "DATABASE_URL is required"},
	}
	for _, tc := range cases {
		err := runIngestion(context.Background(), tc.args)
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Fatalf("args %v: got %v, want %q", tc.args, err, tc.want)
		}
	}
	t.Setenv("WAREHOUSE_MODE", "snowflake")
	if err := runIngestion(context.Background(), nil); err == nil || !strings.Contains(err.Error(), "unsupported warehouse mode") {
		t.Fatal("unsupported warehouse accepted", err)
	}
	t.Setenv("FIREHOSE_OUTBOX_CAPTURE", "invalid")
	if err := runIngestion(context.Background(), nil); err == nil || !strings.Contains(err.Error(), "invalid outbox capture") {
		t.Fatal("invalid capture configuration accepted", err)
	}
}

func TestIngestionStartupPostgres(t *testing.T) {
	if os.Getenv("TEST_INGESTION_TRANSACTIONS") != "true" {
		t.Skip("requires explicitly isolated PostgreSQL fixture")
	}
	dsn := os.Getenv("TEST_INGESTION_DATABASE_URL")
	if dsn == "" {
		t.Fatal("missing isolated ingestion database URL")
	}
	oldDB, oldCapture, oldMirror, oldDraining := db, outboxCapture, firehoseMirror, draining.Load()
	defer func() {
		db, outboxCapture, firehoseMirror = oldDB, oldCapture, oldMirror
		draining.Store(oldDraining)
	}()
	t.Setenv("DATABASE_URL", dsn)
	t.Setenv("WAREHOUSE_MODE", "postgres")
	t.Setenv("FIREHOSE_OUTBOX_CAPTURE", "true")
	t.Setenv("FIREHOSE_ENABLED", "false")
	t.Setenv("PORT", "0")
	// Run the real HTTP lifecycle twice with a disposable loopback client.
	// The reserved port is released immediately before startup.
	for i := 0; i < 2; i++ {
		draining.Store(false)
		listener, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		addr := listener.Addr().String()
		port := strings.Split(addr, ":")[1]
		if err := listener.Close(); err != nil {
			t.Fatal(err)
		}
		t.Setenv("PORT", port)
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		done := make(chan error, 1)
		go func() { done <- runIngestion(ctx, nil) }()
		client := &http.Client{Timeout: 300 * time.Millisecond, Transport: &http.Transport{Proxy: nil, DisableKeepAlives: true}}
		ready := false
		for ctx.Err() == nil {
			resp, err := client.Get("http://" + addr + "/ready")
			if err == nil {
				ready = resp.StatusCode == http.StatusOK
				resp.Body.Close()
				if ready {
					break
				}
			}
			time.Sleep(20 * time.Millisecond)
		}
		cancel()
		err = <-done
		if !ready || err != nil {
			t.Fatal("startup/shutdown contract failed", ready, err)
		}
		if !draining.Load() {
			t.Fatal("shutdown did not enter draining state")
		}
	}
	stopped, stop := context.WithCancel(context.Background())
	stop()
	if err := runIngestion(stopped, nil); err == nil || !strings.Contains(err.Error(), "startup canceled") {
		t.Fatal("canceled startup accepted", err)
	}
	t.Setenv("FIREHOSE_OUTBOX_CAPTURE", "false")
	t.Setenv("FIREHOSE_ENABLED", "true")
	t.Setenv("FIREHOSE_DELIVERY_STREAM", "")
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := runIngestion(ctx, nil); err == nil || !strings.Contains(err.Error(), "could not configure Firehose mirror") {
		t.Fatal("invalid mirror configuration accepted", err)
	}
}
