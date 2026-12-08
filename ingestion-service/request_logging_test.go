package main

import (
	"bytes"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"testing"
)

func TestStructuredRequestCorrelation(t *testing.T) {
	var output bytes.Buffer
	logger := slog.New(slog.NewJSONHandler(&output, nil))
	handler := withOperationLog(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		http.Error(w, "unauthorized", http.StatusUnauthorized)
	}), logger)
	ids := map[string]bool{}
	for i := 0; i < 2; i++ {
		request := httptest.NewRequest(http.MethodPost, "/log?private=hidden-query", strings.NewReader("hidden-body"))
		request.Header.Set("X-Request-ID", "caller-forged")
		request.Header.Set("Authorization", "Bearer hidden-credential")
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		id := response.Header().Get("X-Request-ID")
		if !regexp.MustCompile("^[0-9a-f]{32}$").MatchString(id) || ids[id] {
			t.Fatalf("invalid or repeated request identity: %q", id)
		}
		ids[id] = true
		var record map[string]any
		if err := json.Unmarshal(output.Bytes(), &record); err != nil {
			t.Fatal(err)
		}
		if record["request_id"] != id || record["status"] != float64(401) || record["completed"] != true || record["service"] != "ingestion-service" {
			t.Fatalf("unexpected log record: %v", record)
		}
		if strings.Contains(output.String(), "hidden-") || strings.Contains(output.String(), "caller-forged") {
			t.Fatal("private request data leaked")
		}
		output.Reset()
	}
}
