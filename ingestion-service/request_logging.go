package main

import (
	"log/slog"
	"net/http"
	"os"
	"time"
)

var operationLogger = slog.New(slog.NewJSONHandler(os.Stderr, &slog.HandlerOptions{ReplaceAttr: func(_ []string, a slog.Attr) slog.Attr {
	if a.Key == slog.MessageKey {
		a.Key = "event"
	}
	return a
}}))

type operationResponse struct {
	http.ResponseWriter
	status int
}

func (w *operationResponse) Unwrap() http.ResponseWriter { return w.ResponseWriter }

func (w *operationResponse) WriteHeader(code int) {
	if w.status != 0 {
		return
	}
	if code >= 100 && code < 200 && code != http.StatusSwitchingProtocols {
		w.ResponseWriter.WriteHeader(code)
		return
	}
	w.status = code
	w.ResponseWriter.WriteHeader(code)
}

func (w *operationResponse) Write(body []byte) (int, error) {
	if w.status == 0 {
		w.WriteHeader(http.StatusOK)
	}
	return w.ResponseWriter.Write(body)
}

// This endpoint does not stream or hijack connections. The ID is generated
// locally for every attempt; caller headers never become log identities.
func withOperationLog(next http.Handler, logger *slog.Logger) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		id, err := generatedEventID()
		if err != nil {
			logger.Error("request_identity_unavailable", "service", "ingestion-service", "operation", "log")
			http.Error(w, "request identity unavailable", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("X-Request-ID", id)
		response := &operationResponse{ResponseWriter: w}
		completed := false
		defer func() {
			status := response.status
			if status == 0 {
				status = http.StatusInternalServerError
				if completed {
					status = http.StatusOK
				}
			}
			logger.Info("operation_completed", "service", "ingestion-service", "operation", "log",
				"request_id", id, "status", status, "duration_ms", float64(time.Since(start))/float64(time.Millisecond),
				"completed", completed)
		}()
		next.ServeHTTP(response, r)
		completed = true
	})
}
