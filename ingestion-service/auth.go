package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"net/http"
	"os"
	"strings"
	"unicode"
)

// Authentication defaults to required. Local is an explicit development-only mode.
func ingestionAuth(next http.Handler) http.Handler {
	mode := os.Getenv("INGESTION_AUTH_MODE")
	if mode == "" {
		mode = "required"
	}
	token := os.Getenv("INGESTION_BEARER_TOKEN")
	configured := len(token) >= 32 && len(token) <= 512 &&
		strings.IndexFunc(token, unicode.IsSpace) == -1
	expected := sha256.Sum256([]byte(token))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if mode == "local" {
			next.ServeHTTP(w, r)
			return
		}
		if mode != "required" || !configured {
			http.Error(w, "ingestion authentication unavailable", http.StatusServiceUnavailable)
			return
		}
		headers := r.Header.Values("Authorization")
		if len(headers) != 1 {
			w.Header().Set("WWW-Authenticate", "Bearer")
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		scheme, provided, ok := strings.Cut(headers[0], " ")
		actual := sha256.Sum256([]byte(provided))
		if !ok || !strings.EqualFold(scheme, "Bearer") ||
			len(provided) > 512 || subtle.ConstantTimeCompare(expected[:], actual[:]) != 1 {
			w.Header().Set("WWW-Authenticate", "Bearer")
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		next.ServeHTTP(w, r)
	})
}
