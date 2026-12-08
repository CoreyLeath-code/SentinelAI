package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestWarehouseUnavailable(t *testing.T) {
	t.Setenv("INGESTION_AUTH_MODE", "local")
	for _, mode := range []string{"postgres", "snowflake", "unknown"} {
		t.Setenv("WAREHOUSE_MODE", mode)
		for _, path := range []string{"/ready", "/log"} {
			method := http.MethodGet
			if path == "/log" {
				method = http.MethodPost
			}
			req := httptest.NewRequest(method, path, strings.NewReader(`{"model_id":"demo"}`))
			w := httptest.NewRecorder()
			newMux().ServeHTTP(w, req)
			if w.Code != http.StatusServiceUnavailable {
				t.Errorf("mode=%s path=%s status=%d", mode, path, w.Code)
			}
		}
	}
}
