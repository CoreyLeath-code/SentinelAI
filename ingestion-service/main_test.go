package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestMuxExposesInstanceHeaderOnlyWhenEnabled(t *testing.T) {
	t.Setenv("EXPOSE_INSTANCE_ID", "true")
	t.Setenv("INSTANCE_ID", "test-replica")

	response := httptest.NewRecorder()
	newMux().ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/health", nil))

	if response.Code != http.StatusOK {
		t.Fatalf("health status = %d, want %d", response.Code, http.StatusOK)
	}
	if got := response.Header().Get("X-Instance-ID"); got != "test-replica" {
		t.Fatalf("X-Instance-ID = %q, want test-replica", got)
	}
}

func TestMuxDoesNotExposeInstanceHeaderByDefault(t *testing.T) {
	t.Setenv("EXPOSE_INSTANCE_ID", "false")
	t.Setenv("INSTANCE_ID", "test-replica")

	response := httptest.NewRecorder()
	newMux().ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/health", nil))

	if got := response.Header().Get("X-Instance-ID"); got != "" {
		t.Fatalf("X-Instance-ID = %q, want no header", got)
	}
}

func TestOperationMetricsRecordAuthenticationOutcomes(t *testing.T) {
	t.Setenv("INGESTION_AUTH_MODE", "required")
	t.Setenv("INGESTION_BEARER_TOKEN", strings.Repeat("m", 64))
	mux := newMux()
	response := httptest.NewRecorder()
	mux.ServeHTTP(response, httptest.NewRequest(http.MethodPost, "/log", nil))
	if response.Code != http.StatusUnauthorized {
		t.Fatalf("missing authentication = %d", response.Code)
	}
	t.Setenv("INGESTION_BEARER_TOKEN", "")
	// Authentication captures configuration at router construction, as at startup.
	mux = newMux()
	response = httptest.NewRecorder()
	mux.ServeHTTP(response, httptest.NewRequest(http.MethodPost, "/log", nil))
	if response.Code != http.StatusServiceUnavailable {
		t.Fatalf("invalid configuration = %d", response.Code)
	}
	response = httptest.NewRecorder()
	mux.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/metrics", nil))
	for _, sample := range []string{
		`ingestion_http_requests_total{code="401"}`,
		`ingestion_http_requests_total{code="503"}`,
		"ingestion_http_request_seconds_count",
	} {
		if !strings.Contains(response.Body.String(), sample) {
			t.Errorf("missing metric sample %s", sample)
		}
	}
}
