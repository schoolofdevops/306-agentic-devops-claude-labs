# Module 11's release 0.5.0: your inventory-api, plus cache.go in package main (a cache warmer that never evicts).
# labs/m11/rca.sh images builds it from a copy of your inventory-api folder with cache.go placed in cmd/server/.
FROM golang:1.27-alpine AS builder
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /inventory-api ./cmd/server

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=builder /inventory-api /inventory-api
COPY testdata/products.json /data/products.json
ENV PORT=8081 DATA_PATH=/data/products.json
USER 65532:65532
EXPOSE 8081
ENTRYPOINT ["/inventory-api"]
