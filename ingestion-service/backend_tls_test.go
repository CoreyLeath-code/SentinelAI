package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/pem"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestBackendTLSConfigAndProbe(t *testing.T) {
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/ready":
			w.WriteHeader(http.StatusOK)
		case "/redirect":
			http.Redirect(w, r, "/ready", http.StatusFound)
		default:
			w.WriteHeader(http.StatusServiceUnavailable)
		}
	}))
	defer server.Close()

	dir := t.TempDir()
	certPath := filepath.Join(dir, "cert.pem")
	keyPath := filepath.Join(dir, "key.pem")
	cert := server.TLS.Certificates[0]
	key, err := x509.MarshalPKCS8PrivateKey(cert.PrivateKey)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(certPath, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: cert.Certificate[0]}), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(keyPath, pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: key}), 0600); err != nil {
		t.Fatal(err)
	}
	if config, err := serverTLSConfig("", "", ""); config != nil || err != nil {
		t.Fatal("default HTTP mode changed", err)
	}
	for _, args := range [][3]string{
		{"unknown", certPath, keyPath}, {"", certPath, keyPath},
		{"required", "", keyPath}, {"required", certPath, ""},
		{"required", certPath, filepath.Join(dir, "missing")},
	} {
		if config, err := serverTLSConfig(args[0], args[1], args[2]); config != nil || err == nil {
			t.Fatal("invalid configuration accepted")
		}
	}
	config, err := serverTLSConfig("required", certPath, keyPath)
	if err != nil || config.MinVersion != tls.VersionTLS12 || len(config.Certificates) != 1 {
		t.Fatal("valid configuration rejected", err)
	}
	name := server.Certificate().DNSNames[0]
	if err := probeTLSReady(server.URL+"/ready", certPath, name); err != nil {
		t.Fatal(err)
	}
	for _, args := range [][3]string{
		{server.URL + "/ready", certPath, "wrong.invalid"},
		{server.URL + "/not-ready", certPath, name},
		{server.URL + "/redirect", certPath, name},
		{server.URL + "/ready", keyPath, name},
		{server.URL + "/ready", filepath.Join(dir, "missing"), name},
	} {
		if err := probeTLSReady(args[0], args[1], args[2]); err == nil {
			t.Fatal("invalid probe succeeded")
		}
	}
	previous := draining.Load()
	defer draining.Store(previous)
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	if err := serveUntilShutdown(context.Background(), &http.Server{
		Addr: listener.Addr().String(), Handler: newMux(), TLSConfig: config,
	}, nil); err == nil {
		t.Fatal("TLS bind failure not propagated")
	}
}

func TestIngestionRejectsInvalidTLSBeforeWarehouseStartup(t *testing.T) {
	t.Setenv("INGESTION_TLS_MODE", "required")
	t.Setenv("INGESTION_TLS_CERT_FILE", "")
	t.Setenv("INGESTION_TLS_KEY_FILE", "")
	if err := runIngestion(context.Background(), nil); err == nil || err.Error() != "invalid ingestion TLS configuration" {
		t.Fatal("missing TLS configuration did not fail closed", err)
	}
}

func TestIngestionReadinessUsesListenerPort(t *testing.T) {
	for _, port := range []string{"", "8443"} {
		t.Setenv("PORT", port)
		expected := port
		if expected == "" {
			expected = "8080"
		}
		if got := ingestionReadinessURL(); got != "https://127.0.0.1:"+expected+"/ready" {
			t.Fatal("readiness port does not match listener", got)
		}
	}
}
