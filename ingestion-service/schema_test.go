package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// Exercise the real request model and the existing /log HTTP contract.
// Valid requests must not be acknowledged when durable storage is absent.
func TestIngestionSchemaContract(t *testing.T) {
	const valid = `{"model_id":"demo","model_version":"v1","latency_ms":12,"tokens_in":3,"tokens_out":4,"status":"ok","features":{"score":0.5},"timestamp":"2026-01-01T00:00:00Z"}`
	var entry InferenceLog
	if err := json.Unmarshal([]byte(valid), &entry); err != nil {
		t.Fatal(err)
	}
	if entry.ModelID != "demo" || entry.ModelVersion != "v1" || entry.LatencyMs != 12 ||
		entry.TokensIn != 3 || entry.TokensOut != 4 || entry.Status != "ok" ||
		entry.Features["score"] != float64(0.5) || !entry.Timestamp.Equal(time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("unexpected decoded contract: %+v", entry)
	}
	t.Setenv("INGESTION_AUTH_MODE", "required")
	t.Setenv("INGESTION_BEARER_TOKEN", "0123456789abcdef0123456789abcdef")
	t.Setenv("WAREHOUSE_MODE", "postgres")
	for _, tc := range []struct {
		body string
		want int
	}{
		{valid, http.StatusServiceUnavailable},
		{`{"model_id":12}`, http.StatusBadRequest},
		{`{"latency_ms":1.5}`, http.StatusBadRequest},
		{`{"tokens_in":"3"}`, http.StatusBadRequest},
		{`{"features":[]}`, http.StatusBadRequest},
		{`{"timestamp":"invalid"}`, http.StatusBadRequest},
		{`{"status":true}`, http.StatusBadRequest},
		{`{"model_id":"demo","unexpected":true}`, http.StatusBadRequest},
		{`{}`, http.StatusUnprocessableEntity},
		{`{"model_id":"  "}`, http.StatusUnprocessableEntity},
		{`{"model_id":"demo","latency_ms":-1}`, http.StatusUnprocessableEntity},
		{`{"model_id":"demo","tokens_in":2147483648}`, http.StatusUnprocessableEntity},
		{`{"model_id":"demo","tokens_out":-1}`, http.StatusUnprocessableEntity},
		{`{"model_id":"demo","event_id":"bad id"}`, http.StatusUnprocessableEntity},
		{`{"model_id":"demo","status":"bad\nvalue"}`, http.StatusUnprocessableEntity},
	} {
		req := httptest.NewRequest(http.MethodPost, "/log", strings.NewReader(tc.body))
		req.Header.Set("Authorization", "Bearer 0123456789abcdef0123456789abcdef")
		w := httptest.NewRecorder()
		newMux().ServeHTTP(w, req)
		if w.Code != tc.want {
			t.Errorf("body=%s status=%d want=%d", tc.body, w.Code, tc.want)
		}
	}
}
