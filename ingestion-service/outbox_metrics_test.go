package main

import (
	"context"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
)

func TestOutboxHealthCollector(t *testing.T) {
	c:=&outboxHealthCollector{}
	registry:=prometheus.NewRegistry()
	registry.MustRegister(c)
	read:=func()map[string]float64{
		t.Helper()
		families,err:=registry.Gather()
		if err!=nil {t.Fatal(err)}
		values:=map[string]float64{}
		for _,f:=range families {
			if len(f.Metric)!=1 || len(f.Metric[0].Label)!=0 {t.Fatal("unexpected metric labels or cardinality")}
			values[f.GetName()]=f.Metric[0].GetGauge().GetValue()
		}
		return values
	}
	if values:=read();len(values)!=1 || values["sentinel_outbox_capture_enabled"]!=0 {t.Fatal(values)}
	c.enabled=true
	c.refresh(context.Background())
	if values:=read();len(values)!=2 || values["sentinel_outbox_snapshot_ok"]!=0 {t.Fatal(values)}
	c.snapshot.Store(&outboxHealthSnapshot{records:3,bytes:100,dead:1,retrying:1,oldest:301,consistent:true,observed:time.Now()})
	values:=read()
	if len(values)!=11 || values["sentinel_outbox_queued_records"]!=3 || values["sentinel_outbox_dead_letters"]!=1 || values["sentinel_outbox_ledger_consistent"]!=1 || values["sentinel_outbox_snapshot_ok"]!=1 {t.Fatal(values)}
	c.snapshot.Store(&outboxHealthSnapshot{observed:time.Now().Add(-time.Minute)})
	if values:=read();len(values)!=2 || values["sentinel_outbox_snapshot_ok"]!=0 {t.Fatal("stale metrics were exposed",values)}
}
