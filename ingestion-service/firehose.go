package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/firehose"
	"github.com/aws/aws-sdk-go-v2/service/firehose/types"
	"github.com/prometheus/client_golang/prometheus"
)

const (
	defaultFirehoseQueueSize = 1000
	maxFirehoseQueueSize = 10000
	maxFirehoseQueueBytes = 32 * 1024 * 1024
	maxFirehoseRecordBytes = 1000 * 1024
	firehosePublishTimeout   = 5 * time.Second
)

var firehoseRecordsTotal = prometheus.NewCounterVec(
	prometheus.CounterOpts{
		Name: "ingestion_firehose_records_total",
		Help: "Inference telemetry records handled by the optional Amazon Data Firehose mirror.",
	},
	[]string{"status"},
)

func init() {
	prometheus.MustRegister(firehoseRecordsTotal)
}

type firehoseAPI interface {
	PutRecord(context.Context, *firehose.PutRecordInput, ...func(*firehose.Options)) (*firehose.PutRecordOutput, error)
}

type firehosePublisher struct {
	client     firehoseAPI
	streamName string
}

type firehoseDispatcher struct {
	publisher *firehosePublisher
	queue     chan []byte
	mu sync.Mutex
	closed bool
	queuedBytes int
	ctx context.Context
	cancel context.CancelFunc
	done chan struct{}
}

func newFirehoseDispatcher() (*firehoseDispatcher, error) {
	if !strings.EqualFold(strings.TrimSpace(os.Getenv("FIREHOSE_ENABLED")), "true") {
		return nil, nil
	}

	streamName := strings.TrimSpace(os.Getenv("FIREHOSE_DELIVERY_STREAM"))
	if streamName == "" {
		return nil, errors.New("FIREHOSE_DELIVERY_STREAM is required when FIREHOSE_ENABLED=true")
	}

	region := strings.TrimSpace(os.Getenv("AWS_REGION"))
	if region == "" {
		region = "us-east-1"
	}

	queueSize := defaultFirehoseQueueSize
	if raw := strings.TrimSpace(os.Getenv("FIREHOSE_QUEUE_SIZE")); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil || parsed < 1 || parsed > maxFirehoseQueueSize {
			return nil, errors.New("FIREHOSE_QUEUE_SIZE must be between 1 and 10000")
		}
		queueSize = parsed
	}

	cfg, err := config.LoadDefaultConfig(context.Background(), config.WithRegion(region))
	if err != nil {
		return nil, fmt.Errorf("load AWS configuration: %w", err)
	}

	return startFirehoseDispatcher(&firehosePublisher{
		client: firehose.NewFromConfig(cfg), streamName: streamName,
	}, queueSize), nil
}

func startFirehoseDispatcher(publisher *firehosePublisher, queueSize int) *firehoseDispatcher {
	ctx, cancel := context.WithCancel(context.Background())
	d := &firehoseDispatcher{
		publisher: publisher,
		queue: make(chan []byte, queueSize),
		ctx: ctx, cancel: cancel, done: make(chan struct{}),
	}
	go d.run()
	return d
}

func (d *firehoseDispatcher) enqueue(entry InferenceLog) {
	payload, err := encodeFirehoseRecord(entry)
	if err != nil || len(payload) > maxFirehoseRecordBytes {
		firehoseRecordsTotal.WithLabelValues("oversized_or_invalid").Inc()
		return
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.closed {
		firehoseRecordsTotal.WithLabelValues("shutdown_dropped").Inc()
		return
	}
	if d.queuedBytes + len(payload) > maxFirehoseQueueBytes {
		firehoseRecordsTotal.WithLabelValues("dropped").Inc()
		return
	}
	select {
	case d.queue <- payload:
		d.queuedBytes += len(payload)
		firehoseRecordsTotal.WithLabelValues("queued").Inc()
	default:
		firehoseRecordsTotal.WithLabelValues("dropped").Inc()
	}
}

// shutdown is safe to call concurrently with enqueue and is idempotent.
// On deadline, cancel the in-flight SDK operation and abandon queued records.
func (d *firehoseDispatcher) shutdown(ctx context.Context) error {
	d.mu.Lock()
	if !d.closed {
		d.closed = true
		close(d.queue)
	}
	d.mu.Unlock()
	select {
	case <-d.done:
		d.cancel()
		return nil
	case <-ctx.Done():
		d.cancel()
		return ctx.Err()
	}
}

func (d *firehoseDispatcher) run() {
	defer close(d.done)
	for payload := range d.queue {
		d.mu.Lock()
		d.queuedBytes -= len(payload)
		d.mu.Unlock()
		if d.ctx.Err() != nil {
			firehoseRecordsTotal.WithLabelValues("shutdown_dropped").Inc()
			continue
		}
		ctx, cancel := context.WithTimeout(d.ctx, firehosePublishTimeout)
		err := d.publisher.publishBytes(ctx, payload)
		cancel()
		if err != nil {
			firehoseRecordsTotal.WithLabelValues("error").Inc()
			log.Print("firehose mirror publish failed")
			continue
		}
		firehoseRecordsTotal.WithLabelValues("delivered").Inc()
	}
}

func (p *firehosePublisher) publish(ctx context.Context, entry InferenceLog) error {
	payload, err := encodeFirehoseRecord(entry)
	if err != nil {
		return err
	}
	return p.publishBytes(ctx, payload)
}

func (p *firehosePublisher) publishBytes(ctx context.Context, payload []byte) error {
	_, err := p.client.PutRecord(ctx, &firehose.PutRecordInput{
		DeliveryStreamName: &p.streamName,
		Record: &types.Record{Data: payload},
	})
	if err != nil {
		return fmt.Errorf("put record: %w", err)
	}
	return nil
}

func encodeFirehoseRecord(entry InferenceLog) ([]byte, error) {
	payload, err := json.Marshal(entry)
	if err != nil {
		return nil, fmt.Errorf("marshal inference log: %w", err)
	}

	// Firehose concatenates records inside delivered objects. NDJSON keeps each
	// inference event independently parseable after buffering and compression.
	return append(payload, '\n'), nil
}
