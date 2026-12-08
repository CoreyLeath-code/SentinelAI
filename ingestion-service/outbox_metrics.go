package main

import (
	"context"
	"database/sql"
	"sync/atomic"
	"time"

	"github.com/prometheus/client_golang/prometheus"
)

type outboxHealthSnapshot struct {
	records, bytes, dead, retrying, expired int64
	oldest float64
	consistent bool
	observed time.Time
}

type outboxHealthCollector struct {
	database *sql.DB
	enabled bool
	snapshot atomic.Pointer[outboxHealthSnapshot]
}

var outboxHealthMetrics = []struct{name, help string}{
	{"capture_enabled","Whether durable outbox capture is configured on this ingestion replica."},
	{"snapshot_ok","Whether a recent aggregate database snapshot is available."},
	{"queued_records","Total stored active and dead-letter outbox records."},
	{"queued_bytes","Total serialized payload bytes in the outbox."},
	{"dead_letters","Quarantined records awaiting operator action."},
	{"retrying_records","Active records previously attempted and not currently leased."},
	{"expired_leases","Active records with expired leases."},
	{"oldest_active_seconds","Age in seconds of the oldest active outbox record."},
	{"ledger_consistent","Whether record and byte totals match the capacity ledger."},
	{"record_capacity","Maximum combined active and dead-letter records."},
	{"byte_capacity","Maximum combined logical payload bytes."},
}

func outboxMetricDesc(i int) *prometheus.Desc {
	m:=outboxHealthMetrics[i]
	return prometheus.NewDesc("sentinel_outbox_"+m.name,m.help,nil,nil)
}

func (c *outboxHealthCollector) Describe(ch chan<- *prometheus.Desc) {
	for i:=range outboxHealthMetrics {ch<-outboxMetricDesc(i)}
}

func (c *outboxHealthCollector) Collect(ch chan<- prometheus.Metric) {
	emit:=func(i int,value float64){ch<-prometheus.MustNewConstMetric(outboxMetricDesc(i),prometheus.GaugeValue,value)}
	if !c.enabled {emit(0,0);return}
	emit(0,1)
	s:=c.snapshot.Load()
	if s==nil || time.Since(s.observed)>45*time.Second {
		emit(1,0)
		return
	}
	emit(1,1)
	emit(2,float64(s.records))
	emit(3,float64(s.bytes))
	emit(4,float64(s.dead))
	emit(5,float64(s.retrying))
	emit(6,float64(s.expired))
	emit(7,s.oldest)
	if s.consistent {emit(8,1)} else {emit(8,0)}
	emit(9,maxOutboxRecords)
	emit(10,maxOutboxBytes)
}

// Poll independently of scrape requests. A failed query clears old values;
// unavailable measurements must never look like an empty queue.
func (c *outboxHealthCollector) refresh(ctx context.Context) {
	if !c.enabled || c.database==nil {return}
	ctx,cancel:=context.WithTimeout(ctx,2*time.Second)
	defer cancel()
	s:=&outboxHealthSnapshot{}
	err:=c.database.QueryRowContext(ctx,"SELECT * FROM public.firehose_outbox_health()").Scan(
		&s.records,&s.bytes,&s.dead,&s.retrying,&s.expired,&s.oldest,&s.consistent)
	if err!=nil {c.snapshot.Store(nil);return}
	s.observed=time.Now()
	c.snapshot.Store(s)
}

func (c *outboxHealthCollector) run(ctx context.Context) {
	if !c.enabled {return}
	ticker:=time.NewTicker(15*time.Second)
	defer ticker.Stop()
	for {
		c.refresh(ctx)
		select {
		case <-ctx.Done():return
		case <-ticker.C:
		}
	}
}
