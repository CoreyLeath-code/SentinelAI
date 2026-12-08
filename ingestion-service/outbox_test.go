package main

import "testing"

func TestOutboxCaptureConfiguration(t *testing.T) {
	for _, tc := range []struct {
		capture, mirror string
		want, invalid bool
	}{
		{"", "false", false, false},
		{"false", "true", false, false},
		{"true", "false", true, false},
		{" TRUE ", "false", true, false},
		{"true", "true", false, true},
		{"unknown", "false", false, true},
	} {
		t.Setenv("FIREHOSE_OUTBOX_CAPTURE", tc.capture)
		t.Setenv("FIREHOSE_ENABLED", tc.mirror)
		got, err := configuredOutboxCapture()
		if got != tc.want || (err != nil) != tc.invalid {
			t.Errorf("capture=%q mirror=%q got=%v err=%v", tc.capture, tc.mirror, got, err)
		}
	}
}
