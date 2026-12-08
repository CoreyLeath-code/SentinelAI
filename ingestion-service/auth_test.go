package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestIngestionAuth(t *testing.T) {
	const token = "0123456789abcdef0123456789abcdef"
	for _, tc := range []struct {
		name, mode, secret, header string
		want int
	}{
		{"default missing configuration", "", "", "", 503},
		{"invalid mode", "unexpected", token, "Bearer " + token, 503},
		{"short token", "required", "short", "Bearer short", 503},
		{"missing header", "required", token, "", 401},
		{"invalid header", "required", token, "Basic " + token, 401},
		{"wrong token", "required", token, "Bearer wrong", 401},
		{"valid token", "", token, "Bearer " + token, 204},
		{"local opt in", "local", "", "", 204},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("INGESTION_AUTH_MODE", tc.mode)
			t.Setenv("INGESTION_BEARER_TOKEN", tc.secret)
			called := false
			handler := ingestionAuth(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				called = true
				w.WriteHeader(http.StatusNoContent)
			}))
			req := httptest.NewRequest(http.MethodPost, "/log", nil)
			if tc.header != "" {
				req.Header.Set("Authorization", tc.header)
			}
			w := httptest.NewRecorder()
			handler.ServeHTTP(w, req)
			if w.Code != tc.want || called != (tc.want == 204) {
				t.Fatalf("status=%d, handler called=%v, want status=%d", w.Code, called, tc.want)
			}
			if tc.want == 401 && w.Header().Get("WWW-Authenticate") != "Bearer" {
				t.Fatal("missing authentication challenge")
			}
		})
	}
}

func TestIngestionRejectsMalformedAndOversizedBodies(t *testing.T) {
	t.Setenv("INGESTION_AUTH_MODE", "required")
	const token = "0123456789abcdef0123456789abcdef"
	t.Setenv("INGESTION_BEARER_TOKEN", token)
	for _, tc := range []struct {
		body string
		want int
	}{
		{"{", 400},
		{"{} {}", 400},
		{"{}" + strings.Repeat(" ", 1024*1024), 413},
	} {
		req := httptest.NewRequest(http.MethodPost, "/log", strings.NewReader(tc.body))
		req.Header.Set("Authorization", "Bearer " + token)
		w := httptest.NewRecorder()
		newMux().ServeHTTP(w, req)
		if w.Code != tc.want {
			t.Fatalf("status=%d, want=%d", w.Code, tc.want)
		}
	}
}
