# ingestion-service — multi-stage Go build
FROM golang:1.26.10-alpine@sha256:87c65a688975c0b1d4585d204874c45ca78354670e3a5f11368c5a492303d696 AS builder
WORKDIR /app
COPY go.mod go.sum* ./
ENV GOTOOLCHAIN=local
RUN go version && go mod download
COPY *.go ./
RUN CGO_ENABLED=0 GOOS=linux go build -o sentinel-ingestion .

# ── Minimal runtime ─────────────────────────────────────────────────────────
FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
RUN apk upgrade --no-cache \
    && apk add --no-cache ca-certificates \
    && addgroup -g 10001 sentinel \
    && adduser -D -H -u 10001 -G sentinel sentinel
WORKDIR /app
COPY --from=builder /app/sentinel-ingestion .

USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD wget -qO- http://localhost:8080/health || exit 1

CMD ["./sentinel-ingestion"]
