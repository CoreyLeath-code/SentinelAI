package main

import (
	"encoding/json"
	"testing"
	"time"
)

func TestEventIdentity(t *testing.T) {
	for _, id := range []string{"abc-123", "producer_1.42", "A"} {
		if !validEventID(id) {
			t.Errorf("valid identity rejected: %q", id)
		}
	}
	for _, id := range []string{"", "bad id", "a/b", "秘密", string(make([]byte, 129))} {
		if validEventID(id) {
			t.Errorf("invalid identity accepted: %q", id)
		}
	}
	first, err := generatedEventID()
	if err != nil {
		t.Fatal(err)
	}
	second, err := generatedEventID()
	if err != nil || first == second || len(first) != 32 || !validEventID(first) {
		t.Fatal("unexpected generated identity")
	}
}

func TestPayloadFingerprint(t *testing.T) {
	first := InferenceLog{EventID: "first", ModelID: "demo", Features: map[string]interface{}{"x": json.Number("1"), "y": "a"}}
	second := InferenceLog{EventID: "second", ModelID: "demo", Status: "ok", Features: map[string]interface{}{"y": "a", "x": json.Number("1")}}
	a, err := payloadFingerprint(first)
	if err != nil {
		t.Fatal(err)
	}
	b, err := payloadFingerprint(second)
	if err != nil || a != b || len(a) != 64 {
		t.Fatal("equivalent client requests must fingerprint identically")
	}
	second.LatencyMs = 1
	b, err = payloadFingerprint(second)
	if err != nil || a == b {
		t.Fatal("changed telemetry must conflict")
	}
	second.LatencyMs = 0
	second.Timestamp = time.Now().UTC()
	b, err = payloadFingerprint(second)
	if err != nil || a == b {
		t.Fatal("explicit timestamp must affect fingerprint")
	}
}
