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
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"encoding/hex"
	"errors"
	"io"
	"log"
	"net/http"
	"os"
	"os/signal"
	"sync/atomic"
	"syscall"
	"strings"
	"time"
	"unicode"

	"github.com/lib/pq"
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
	ingestHTTPRequests = prometheus.NewCounterVec(prometheus.CounterOpts{
		Name: "ingestion_http_requests_total",
		Help: "Completed ingestion endpoint requests by HTTP response code.",
	}, []string{"code"})
	ingestHTTPDuration = prometheus.NewHistogramVec(prometheus.HistogramOpts{
		Name: "ingestion_http_request_seconds",
		Help: "Ingestion endpoint request duration including authentication.",
		Buckets: prometheus.DefBuckets,
	}, nil)
	ingestLatency = prometheus.NewHistogram(prometheus.HistogramOpts{
		Name:    "ingestion_handler_seconds",
		Help:    "Handler latency in seconds.",
		Buckets: prometheus.DefBuckets,
	})
)

func init() {
	prometheus.MustRegister(ingestTotal, ingestLatency, ingestHTTPRequests, ingestHTTPDuration)
}

// ---------------------------------------------------------------------------
// Request / response types
// ---------------------------------------------------------------------------

type InferenceLog struct {
	EventID string `json:"event_id,omitempty"`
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
	if entry.EventID != "" && !validEventID(entry.EventID) {
		return false
	}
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

// IDs are scoped to the dedicated warehouse, not to an individual model.
func validEventID(id string) bool {
	if len(id) < 1 || len(id) > 128 {
		return false
	}
	for _, ch := range id {
		if !(ch >= 'a' && ch <= 'z' || ch >= 'A' && ch <= 'Z' || ch >= '0' && ch <= '9' || ch == '-' || ch == '_' || ch == '.') {
			return false
		}
	}
	return true
}

// Hash the normalized client payload before assigning a server timestamp.
// Identical retries with an omitted timestamp therefore have the same hash.
func payloadFingerprint(entry InferenceLog) (string, error) {
	entry.EventID = ""
	entry.Timestamp = entry.Timestamp.UTC()
	if entry.Status == "" {
		entry.Status = "ok"
	}
	payload, err := json.Marshal(entry)
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(payload)
	return hex.EncodeToString(digest[:]), nil
}

func generatedEventID() (string, error) {
	var bytes [16]byte
	if _, err := rand.Read(bytes[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(bytes[:]), nil
}

func warehouseReady(ctx context.Context) bool {
	if configuredWarehouse() != "postgres" || db == nil {
		return false
	}
	rows, err := db.QueryContext(ctx, "SELECT event_id, payload_sha256 FROM public.inference_logs LIMIT 0")
	if err != nil {
		return false
	}
	if err := rows.Close(); err != nil || rows.Err() != nil {
		return false
	}
	if outboxCapture {
		var exists bool
		if err := db.QueryRowContext(ctx, "SELECT singleton FROM public.firehose_outbox_budget WHERE singleton").Scan(&exists); err != nil || !exists {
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

var draining atomic.Bool
var outboxCapture bool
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
	if draining.Load() || !warehouseReady(ctx) {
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
	mux.Handle("/log", withOptionalInstanceID(promhttp.InstrumentHandlerCounter(ingestHTTPRequests,
		promhttp.InstrumentHandlerDuration(ingestHTTPDuration, withOperationLog(ingestionAuth(http.HandlerFunc(logHandler)), operationLogger)))))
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

	if draining.Load() {
		ingestTotal.WithLabelValues("draining").Inc()
		http.Error(w, "service draining", http.StatusServiceUnavailable)
		return
	}

	r.Body = http.MaxBytesReader(w, r.Body, 1024*1024)
	var entry InferenceLog
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	decoder.UseNumber()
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
	fingerprint, err := payloadFingerprint(entry)
	if err != nil {
		ingestTotal.WithLabelValues("invalid").Inc()
		http.Error(w, "invalid telemetry fields", http.StatusUnprocessableEntity)
		return
	}
	if entry.EventID == "" {
		entry.EventID, err = generatedEventID()
		if err != nil {
			http.Error(w, "event identity unavailable", http.StatusServiceUnavailable)
			return
		}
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
	var executor interface {
		ExecContext(context.Context, string, ...any) (sql.Result, error)
		QueryRowContext(context.Context, string, ...any) *sql.Row
	} = db
	var tx *sql.Tx
	var outboxPayload []byte
	if outboxCapture {
		outboxPayload, err = encodeFirehoseRecord(entry)
		if err != nil || len(outboxPayload) > maxFirehoseRecordBytes {
			http.Error(w, "telemetry exceeds durable mirror record limit", http.StatusUnprocessableEntity)
			return
		}
		tx, err = db.BeginTx(ctx, nil)
		if err != nil {
			http.Error(w, "warehouse unavailable", http.StatusServiceUnavailable)
			return
		}
		defer tx.Rollback()
		executor = tx
	}
	result, err := executor.ExecContext(ctx, `
		INSERT INTO public.inference_logs
		  (model_id, model_version, latency_ms, tokens_in, tokens_out, status, features, created_at, event_id, payload_sha256)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
		ON CONFLICT (event_id) DO NOTHING`,
		entry.ModelID, entry.ModelVersion, entry.LatencyMs,
		entry.TokensIn, entry.TokensOut, entry.Status,
		string(featuresJSON), entry.Timestamp, entry.EventID, fingerprint,
	)
	if err != nil {
		log.Print("warehouse insert failed")
		ingestTotal.WithLabelValues("db_error").Inc()
		http.Error(w, "warehouse unavailable", http.StatusServiceUnavailable)
		return
	}
	affected, err := result.RowsAffected()
	if err != nil {
		http.Error(w, "warehouse unavailable", http.StatusServiceUnavailable)
		return
	}
	if affected == 0 {
		// Separate statement observes the committed winner of a concurrent insert.
		var stored string
		err = executor.QueryRowContext(ctx, "SELECT payload_sha256 FROM public.inference_logs WHERE event_id = $1", entry.EventID).Scan(&stored)
		if err != nil {
			http.Error(w, "warehouse unavailable", http.StatusServiceUnavailable)
			return
		}
		if stored != fingerprint {
			ingestTotal.WithLabelValues("conflict").Inc()
			http.Error(w, "event identity already used for different telemetry", http.StatusConflict)
			return
		}
		ingestTotal.WithLabelValues("duplicate").Inc()
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		json.NewEncoder(w).Encode(map[string]string{"status": "accepted", "event_id": entry.EventID})
		return
	}

	if tx != nil {
		if err := captureOutbox(ctx, tx, entry.EventID, outboxPayload); err != nil {
			if errors.Is(err, errOutboxFull) {
				ingestTotal.WithLabelValues("outbox_full").Inc()
			} else {
				ingestTotal.WithLabelValues("outbox_error").Inc()
				var pgErr *pq.Error
				if errors.As(err, &pgErr) {
					log.Printf("outbox capture failed (SQLSTATE=%s)", pgErr.Code)
				} else {
					log.Print("outbox capture failed")
				}
			}
			http.Error(w, "durable mirror unavailable", http.StatusServiceUnavailable)
			return
		}
		if err := tx.Commit(); err != nil {
			ingestTotal.WithLabelValues("db_error").Inc()
			http.Error(w, "warehouse unavailable", http.StatusServiceUnavailable)
			return
		}
		firehoseRecordsTotal.WithLabelValues("outbox_captured").Inc()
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
	json.NewEncoder(w).Encode(map[string]string{"status": "accepted", "event_id": entry.EventID})
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := runIngestion(ctx, os.Args[1:]); err != nil {
		stop()
		log.Fatal(err)
	}
}

// runIngestion owns one process lifecycle. Tests invoke it serially because
// the reference HTTP handlers use process-wide configuration and metrics.
func runIngestion(ctx context.Context, args []string) error {
	if len(args) > 0 && args[0] == "irsa-identity-check" {
		if len(args) != 2 {
			return errors.New("usage: sentinel-ingestion irsa-identity-check EXPECTED_ROLE_ARN")
		}
		if err := runIRSAIdentityCheck(ctx, args[1]); err != nil {
			return err
		}
		log.Print("EKS web identity STS assumed role verified")
		return nil
	}
	if len(args) == 1 && args[0] == "tls-ready" {
		return probeTLSReady(ingestionReadinessURL(), "/run/backend-ca/ca.crt", "ingestion-service")
	}
	if len(args) > 0 && args[0] == "outbox-discard" {
		if len(args) != 3 || args[2] != "--confirm" {
			return errors.New("usage: sentinel-ingestion outbox-discard EVENT_ID --confirm")
		}
		if err := runOutboxDiscard(ctx, args[1]); err != nil {
			return errors.New("outbox discard failed; verify age, event state and operator configuration")
		}
		log.Print("expired dead letter discarded; primary event preserved")
		return nil
	}
	if len(args) > 0 && args[0] == "outbox-replay" {
		if len(args) != 2 {
			return errors.New("usage: sentinel-ingestion outbox-replay EVENT_ID")
		}
		if err := runOutboxReplay(ctx, args[1]); err != nil {
			return errors.New("outbox replay failed; verify event state and operator configuration")
		}
		log.Print("dead-letter replay scheduled")
		return nil
	}
	if len(args) > 0 {
		if len(args) != 1 || args[0] != "outbox-worker" {
			return errors.New("unknown command")
		}
		if err := runOutboxWorker(ctx); err != nil {
			return errors.New("outbox worker startup failed")
		}
		return nil
	}
	tlsConfig, tlsErr := serverTLSConfig(os.Getenv("INGESTION_TLS_MODE"), os.Getenv("INGESTION_TLS_CERT_FILE"), os.Getenv("INGESTION_TLS_KEY_FILE"))
	if tlsErr != nil {
		return tlsErr
	}
	var captureErr error
	outboxCapture, captureErr = configuredOutboxCapture()
	if captureErr != nil {
		return errors.New("invalid outbox capture configuration")
	}
	warehouseMode := configuredWarehouse()
	if warehouseMode != "postgres" {
		return errors.New("unsupported warehouse mode; PostgreSQL is required for durable ingestion")
	}
	dsn := os.Getenv("DATABASE_URL")
	if dsn == "" {
		return errors.New("DATABASE_URL is required")
	}
	var openErr error
	db, openErr = sql.Open("postgres", dsn)
	if openErr != nil {
		return errors.New("invalid warehouse configuration")
	}
	defer db.Close()
	db.SetMaxOpenConns(16)
	db.SetMaxIdleConns(4)
	db.SetConnMaxLifetime(30 * time.Minute)
	db.SetConnMaxIdleTime(5 * time.Minute)
	var pingErr error
	for i := 0; i < 10; i++ {
		pingCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
		pingErr = db.PingContext(pingCtx)
		cancel()
		if ctx.Err() != nil {
			return errors.New("ingestion startup canceled")
		}
		if pingErr == nil {
			break
		}
		log.Printf("waiting for postgres (%d/10)", i+1)
		if i < 9 {
			select {
			case <-ctx.Done():
				return errors.New("ingestion startup canceled")
			case <-time.After(3 * time.Second):
			}
		}
	}
	if pingErr != nil {
		return errors.New("could not connect to postgres")
	}
	readyCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
	ready := warehouseReady(readyCtx)
	cancel()
	if !ready {
		return errors.New("warehouse schema or identity permissions unavailable; apply required migrations")
	}
	log.Println("connected to postgres")

	var err error
	firehoseMirror, err = newFirehoseDispatcher()
	if err != nil {
		return errors.New("could not configure Firehose mirror")
	}
	if firehoseMirror != nil {
		log.Print("Amazon Data Firehose mirror enabled")
	}

	port := ingestionPort()

	log.Printf("SentinelAI Ingestion Service running on :%s (warehouse=%s)", port, warehouseMode)
	server := &http.Server{
		Addr: ":" + port,
		Handler: newMux(),
		TLSConfig: tlsConfig,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout: 15 * time.Second,
		WriteTimeout: 20 * time.Second,
		IdleTimeout: 60 * time.Second,
		MaxHeaderBytes: 16 * 1024,
	}
	collectorCtx, stopCollector := context.WithCancel(ctx)
	outboxMetrics := &outboxHealthCollector{database: db, enabled: outboxCapture}
	warehouseMetric := prometheus.NewGaugeFunc(prometheus.GaugeOpts{
		Name: "sentinel_ingestion_warehouse_ready",
		Help: "Whether the warehouse readiness query succeeds (1) or fails (0).",
	}, func() float64 {
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		if warehouseReady(ctx) {
			return 1
		}
		return 0
	})
	prometheus.MustRegister(outboxMetrics, warehouseMetric)
	collectorDone := make(chan struct{})
	go func() {
		defer close(collectorDone)
		outboxMetrics.run(collectorCtx)
	}()
	defer func() {
		stopCollector()
		<-collectorDone
		prometheus.Unregister(warehouseMetric)
		prometheus.Unregister(outboxMetrics)
	}()
	if err := serveUntilShutdown(ctx, server, firehoseMirror); err != nil {
		return errors.New("ingestion shutdown incomplete")
	}
	log.Print("ingestion shutdown complete")
	return nil
}

// Drain HTTP handlers before closing the mirror queue. A forced close cancels
// request contexts; enqueue remains safe even if an exceptional handler lingers.
func serveUntilShutdown(ctx context.Context, server *http.Server, mirror *firehoseDispatcher) error {
	serverErr := make(chan error, 1)
	go func() {
		if server.TLSConfig != nil {
			serverErr <- server.ListenAndServeTLS("", "")
			return
		}
		serverErr <- server.ListenAndServe()
	}()
	var result error
	select {
	case <-ctx.Done():
	case err := <-serverErr:
		if !errors.Is(err, http.ErrServerClosed) {
			result = err
		}
	}
	draining.Store(true)
	httpCtx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	if err := server.Shutdown(httpCtx); err != nil {
		_ = server.Close()
		result = err
	}
	cancel()
	if mirror != nil {
		mirrorCtx, mirrorCancel := context.WithTimeout(context.Background(), 10*time.Second)
		if err := mirror.shutdown(mirrorCtx); err != nil {
			log.Print("firehose mirror drain deadline exceeded")
			// Primary data is already persisted; a mirror timeout is best effort.
		}
		mirrorCancel()
	}
	return result
}
