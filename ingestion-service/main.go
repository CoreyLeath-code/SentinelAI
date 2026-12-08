// ingestion-service/main.go — SentinelAI inference-log ingestion endpoint.
//
// Environment variables:
//   DATABASE_URL              — Postgres DSN (required)
//   WAREHOUSE_MODE            — "postgres" (default); other modes unsupported for writes
//   FIREHOSE_ENABLED          — mirror accepted telemetry to Amazon Data Firehose when true
//   FIREHOSE_DELIVERY_STREAM  — Firehose stream name (required when enabled)
//   FIREHOSE_QUEUE_SIZE       — bounded in-memory mirror queue size (default 1000)
//   AWS_REGION                — AWS region for Firehose (default us-east-1)
//   PORT                      — listen port (default 8080)
package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"os"
	"strings"
	"unicode"
	"time"

	_ "github.com/lib/pq"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// ---------------------------------------------------------------------------
// Metrics
// ---------------------------------------------------------------------------

var (
	ingestTotal = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "ingestion_logs_total",
			Help: "Total inference logs received.",
		},
		[]string{"status"},
	)
	ingestLatency = prometheus.NewHistogram(prometheus.HistogramOpts{
		Name:    "ingestion_handler_seconds",
		Help:    "Handler latency in seconds.",
		Buckets: prometheus.DefBuckets,
	})
)

func init() {
	prometheus.MustRegister(ingestTotal, ingestLatency)
}

// ---------------------------------------------------------------------------
// Request / response types
// ---------------------------------------------------------------------------

type InferenceLog struct {
	ModelID      string                 `json:"model_id"`
	ModelVersion string                 `json:"model_version,omitempty"`
	LatencyMs    int                    `json:"latency_ms"`
	TokensIn     int                    `json:"tokens_in,omitempty"`
	TokensOut    int                    `json:"tokens_out,omitempty"`
	Status       string                 `json:"status,omitempty"`
	Features     map[string]interface{} `json:"features,omitempty"`
	Timestamp    time.Time              `json:"timestamp,omitempty"`
}

// Validate storage-compatible fields before attempting warehouse writes.
func (entry InferenceLog) valid() bool {
	if strings.TrimSpace(entry.ModelID) == "" || len(entry.ModelID) > 128 || len(entry.ModelVersion) > 128 || len(entry.Status) > 64 {
		return false
	}
	for _, value := range []string{entry.ModelID, entry.ModelVersion, entry.Status} {
		if strings.ContainsFunc(value, unicode.IsControl) {
			return false
		}
	}
	for _, value := range []int{entry.LatencyMs, entry.TokensIn, entry.TokensOut} {
		if value < 0 || int64(value) > 2147483647 {
			return false
		}
	}
	return true
}

func configuredWarehouse() string {
	mode := os.Getenv("WAREHOUSE_MODE")
	if mode == "" {
		return "postgres"
	}
	return mode
}

// ---------------------------------------------------------------------------
// Globals
// ---------------------------------------------------------------------------

var db *sql.DB
var firehoseMirror *firehoseDispatcher

// ---------------------------------------------------------------------------
// Handlers
// ---------------------------------------------------------------------------

// healthHandler reports process liveness. It intentionally does not depend on
// Postgres so an orchestrator can distinguish a failed dependency from a dead process.
func healthHandler(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]string{"status": "ok", "service": "ingestion-service"})
}

// readyHandler reports whether this replica can accept durable ingestion writes.
// Firehose is an optional fail-open telemetry mirror, so its health is exposed by
// metrics/logs rather than making the primary ingestion readiness depend on AWS.
func readyHandler(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
	defer cancel()
	if configuredWarehouse() != "postgres" || db == nil || db.PingContext(ctx) != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		json.NewEncoder(w).Encode(map[string]string{"status": "degraded"})
		return
	}
	json.NewEncoder(w).Encode(map[string]string{"status": "ok", "service": "ingestion-service"})
}

func withOptionalInstanceID(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// This header is disabled in normal operation. It is a deterministic
		// test aid for the Compose scaling smoke test, not a public identifier.
		if os.Getenv("EXPOSE_INSTANCE_ID") == "true" {
			instanceID := os.Getenv("INSTANCE_ID")
			if instanceID == "" {
				instanceID, _ = os.Hostname()
			}
			if instanceID != "" {
				w.Header().Set("X-Instance-ID", instanceID)
			}
		}
		next.ServeHTTP(w, r)
	})
}

func newMux() *http.ServeMux {
	mux := http.NewServeMux()
	mux.Handle("/log", withOptionalInstanceID(ingestionAuth(http.HandlerFunc(logHandler))))
	mux.Handle("/health", withOptionalInstanceID(http.HandlerFunc(healthHandler)))
	mux.Handle("/ready", withOptionalInstanceID(http.HandlerFunc(readyHandler)))
	mux.Handle("/metrics", withOptionalInstanceID(promhttp.Handler()))
	return mux
}

func logHandler(w http.ResponseWriter, r *http.Request) {
	timer := prometheus.NewTimer(ingestLatency)
	defer timer.ObserveDuration()

	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}

	r.Body = http.MaxBytesReader(w, r.Body, 1024*1024)
	var entry InferenceLog
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	err := decoder.Decode(&entry)
	if err == nil {
		var extra json.RawMessage
		err = decoder.Decode(&extra)
		if err == io.EOF {
			err = nil
		} else if err == nil {
			err = errors.New("multiple JSON values")
		}
	}
	if err != nil {
		ingestTotal.WithLabelValues("error").Inc()
		var tooLarge *http.MaxBytesError
		if errors.As(err, &tooLarge) {
			http.Error(w, "request too large", http.StatusRequestEntityTooLarge)
		} else {
			http.Error(w, "invalid JSON request", http.StatusBadRequest)
		}
		return
	}

	if !entry.valid() {
		ingestTotal.WithLabelValues("invalid").Inc()
		http.Error(w, "invalid telemetry fields", http.StatusUnprocessableEntity)
		return
	}

	if entry.Status == "" {
		entry.Status = "ok"
	}
	if entry.Timestamp.IsZero() {
		entry.Timestamp = time.Now().UTC()
	}

	if configuredWarehouse() != "postgres" || db == nil {
		ingestTotal.WithLabelValues("db_unavailable").Inc()
		http.Error(w, "warehouse unavailable", http.StatusServiceUnavailable)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	featuresJSON, err := json.Marshal(entry.Features)
	if err != nil {
		ingestTotal.WithLabelValues("invalid").Inc()
		http.Error(w, "invalid telemetry fields", http.StatusUnprocessableEntity)
		return
	}
	_, err = db.ExecContext(ctx, `
		INSERT INTO inference_logs
		  (model_id, model_version, latency_ms, tokens_in, tokens_out, status, features, created_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`,
		entry.ModelID, entry.ModelVersion, entry.LatencyMs,
		entry.TokensIn, entry.TokensOut, entry.Status,
		string(featuresJSON), entry.Timestamp,
	)
	if err != nil {
		log.Print("warehouse insert failed")
		ingestTotal.WithLabelValues("db_error").Inc()
		http.Error(w, "warehouse unavailable", http.StatusServiceUnavailable)
		return
	}

	// The AWS path is intentionally a non-blocking mirror. Queue pressure or a
	// transient Firehose failure is visible in metrics and logs but does not turn
	// telemetry delivery into a failure of the primary ingestion request.
	if firehoseMirror != nil {
		firehoseMirror.enqueue(entry)
	}

	ingestTotal.WithLabelValues("ok").Inc()
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusAccepted)
	json.NewEncoder(w).Encode(map[string]string{"status": "accepted"})
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

func main() {
	warehouseMode := configuredWarehouse()
	if warehouseMode != "postgres" {
		log.Fatal("unsupported warehouse mode; PostgreSQL is required for durable ingestion")
	}
	dsn := os.Getenv("DATABASE_URL")
	if dsn == "" {
		log.Fatal("DATABASE_URL is required")
	}
	var openErr error
	db, openErr = sql.Open("postgres", dsn)
	if openErr != nil {
		log.Fatal("invalid warehouse configuration")
	}
	defer db.Close()
	db.SetMaxOpenConns(16)
	db.SetMaxIdleConns(4)
	db.SetConnMaxLifetime(30 * time.Minute)
	db.SetConnMaxIdleTime(5 * time.Minute)
	var pingErr error
	for i := 0; i < 10; i++ {
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		pingErr = db.PingContext(ctx)
		cancel()
		if pingErr == nil {
			break
		}
		log.Printf("waiting for postgres (%d/10)", i+1)
		if i < 9 {
			time.Sleep(3 * time.Second)
		}
	}
	if pingErr != nil {
		log.Fatal("could not connect to postgres")
	}
	log.Println("connected to postgres")

	var err error
	firehoseMirror, err = newFirehoseDispatcher()
	if err != nil {
		log.Fatalf("could not configure Firehose mirror: %v", err)
	}
	if firehoseMirror != nil {
		log.Printf("Amazon Data Firehose mirror enabled (stream=%s)", firehoseMirror.publisher.streamName)
	}

	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}

	log.Printf("SentinelAI Ingestion Service running on :%s (warehouse=%s)", port, warehouseMode)
	server := &http.Server{
		Addr: ":" + port,
		Handler: newMux(),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout: 15 * time.Second,
		WriteTimeout: 20 * time.Second,
		IdleTimeout: 60 * time.Second,
		MaxHeaderBytes: 16 * 1024,
	}
	log.Fatal(server.ListenAndServe())
}
