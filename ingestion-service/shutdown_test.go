package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/service/firehose"
)

type drainClient struct {
	count atomic.Int64
	started chan struct{}
	block bool
	once sync.Once
}

func (c *drainClient) PutRecord(ctx context.Context, _ *firehose.PutRecordInput, _ ...func(*firehose.Options)) (*firehose.PutRecordOutput, error) {
	c.count.Add(1)
	if c.started != nil {
		c.once.Do(func() { close(c.started) })
	}
	if c.block {
		<-ctx.Done()
		return nil, ctx.Err()
	}
	return &firehose.PutRecordOutput{}, nil
}

func TestMirrorShutdownDrainsAndRejectsLateEnqueue(t *testing.T) {
	client := &drainClient{}
	d := startFirehoseDispatcher(&firehosePublisher{client: client, streamName: "test"}, 16)
	for i := 0; i < 10; i++ {
		d.enqueue(InferenceLog{ModelID: "test"})
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	if err := d.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	d.enqueue(InferenceLog{ModelID: "late"})
	if err := d.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	if client.count.Load() != 10 {
		t.Fatalf("delivered %d, want 10", client.count.Load())
	}
}

func TestMirrorShutdownCancelsBlockedPublish(t *testing.T) {
	client := &drainClient{started: make(chan struct{}), block: true}
	d := startFirehoseDispatcher(&firehosePublisher{client: client, streamName: "test"}, 4)
	d.enqueue(InferenceLog{ModelID: "test"})
	select {
	case <-client.started:
	case <-time.After(time.Second):
		t.Fatal("publisher never started")
	}
	d.enqueue(InferenceLog{ModelID: "queued"})
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()
	if err := d.shutdown(ctx); err != context.DeadlineExceeded {
		t.Fatalf("expected deadline, got %v", err)
	}
	select {
	case <-d.done:
	case <-time.After(time.Second):
		t.Fatal("publisher did not cancel")
	}
	if client.count.Load() != 1 {
		t.Fatal("queued record was attempted after cancellation")
	}
}

func TestMirrorConcurrentEnqueueAndShutdown(t *testing.T) {
	d := startFirehoseDispatcher(&firehosePublisher{client: &drainClient{}, streamName: "test"}, 16)
	var workers sync.WaitGroup
	for i := 0; i < 8; i++ {
		workers.Add(1)
		go func() {
			defer workers.Done()
			for j := 0; j < 100; j++ {
				d.enqueue(InferenceLog{ModelID: "test"})
			}
		}()
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	if err := d.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	workers.Wait()
}

func TestMirrorRejectsOversizedRecord(t *testing.T) {
	client := &drainClient{}
	d := startFirehoseDispatcher(&firehosePublisher{client: client, streamName: "test"}, 4)
	d.enqueue(InferenceLog{ModelID: strings.Repeat("x", maxFirehoseRecordBytes)})
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	if err := d.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	if client.count.Load() != 0 {
		t.Fatal("oversized record reached Firehose")
	}
}

func TestDrainingReadinessAndWriteAdmission(t *testing.T) {
	t.Setenv("INGESTION_AUTH_MODE", "local")
	draining.Store(true)
	defer draining.Store(false)
	for _, path := range []string{"/ready", "/log", "/health"} {
		method := http.MethodGet
		want := http.StatusServiceUnavailable
		if path == "/log" {
			method = http.MethodPost
		}
		if path == "/health" {
			want = http.StatusOK
		}
		w := httptest.NewRecorder()
		newMux().ServeHTTP(w, httptest.NewRequest(method, path, strings.NewReader("{}")))
		if w.Code != want {
			t.Errorf("%s status=%d want=%d", path, w.Code, want)
		}
	}
}
