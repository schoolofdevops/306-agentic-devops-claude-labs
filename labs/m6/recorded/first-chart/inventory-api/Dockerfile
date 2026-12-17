FROM golang:1.27-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/inventory-api ./cmd/server

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/inventory-api /app/inventory-api
COPY testdata/products.json /app/data/products.json
ENV DATA_PATH=/app/data/products.json
USER 65532:65532
EXPOSE 8081
ENTRYPOINT ["/app/inventory-api"]
