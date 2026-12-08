# ingestion-service — multi-stage Go build
FROM golang:1.24-alpine@sha256:8bee1901f1e530bfb4a7850aa7a479d17ae3a18beb6e09064ed54cfd245b7191 AS builder
WORKDIR /app
COPY go.mod go.sum* ./
RUN go mod download
COPY *.go ./
RUN CGO_ENABLED=0 GOOS=linux go build -o sentinel-ingestion .

# ── Minimal runtime ─────────────────────────────────────────────────────────
FROM alpine:3.24
RUN apk add --no-cache ca-certificates \
    && addgroup -g 10001 sentinel \
    && adduser -D -H -u 10001 -G sentinel sentinel
WORKDIR /app
COPY --from=builder /app/sentinel-ingestion .

USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD wget -qO- http://localhost:8080/health || exit 1

CMD ["./sentinel-ingestion"]
