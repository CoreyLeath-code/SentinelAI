package main

import (
	"crypto/tls"
	"crypto/x509"
	"errors"
	"net/http"
	"net"
	"os"
	"time"
)

// Default local HTTP is retained only when no TLS configuration is supplied.
func serverTLSConfig(mode, certFile, keyFile string) (*tls.Config, error) {
	if mode == "" && certFile == "" && keyFile == "" {
		return nil, nil
	}
	if mode != "required" || certFile == "" || keyFile == "" {
		return nil, errors.New("invalid ingestion TLS configuration")
	}
	cert, err := tls.LoadX509KeyPair(certFile, keyFile)
	if err != nil {
		return nil, errors.New("ingestion TLS certificate unavailable or invalid")
	}
	return &tls.Config{MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{cert}}, nil
}

// Probe the local replica, not another replica selected by service DNS.
// The expected DNS identity is independent of the loopback destination.
func probeTLSReady(url, caFile, serverName string) error {
	pemBytes, err := os.ReadFile(caFile)
	if err != nil {
		return errors.New("ingestion probe CA unavailable")
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(pemBytes) {
		return errors.New("invalid ingestion probe CA")
	}
	transport := &http.Transport{TLSClientConfig: &tls.Config{
		MinVersion: tls.VersionTLS12, RootCAs: roots, ServerName: serverName,
	}}
	defer transport.CloseIdleConnections()
	client := &http.Client{
		Transport: transport,
		Timeout: 4 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	response, err := client.Get(url)
	if err != nil {
		return errors.New("verified ingestion readiness request failed")
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return errors.New("ingestion not ready")
	}
	return nil
}

func ingestionPort() string {
	if port := os.Getenv("PORT"); port != "" {
		return port
	}
	return "8080"
}

func ingestionReadinessURL() string {
	return "https://" + net.JoinHostPort("127.0.0.1", ingestionPort()) + "/ready"
}
