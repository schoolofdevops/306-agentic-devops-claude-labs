package handler

import (
	"net/http"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

var (
	requestsTotal = promauto.NewCounterVec(prometheus.CounterOpts{
		Name: "http_requests_total",
		Help: "HTTP responses sent.",
	}, []string{"method", "route", "status"})
	requestDuration = promauto.NewHistogramVec(prometheus.HistogramOpts{
		Name:    "http_request_duration_seconds",
		Help:    "Time from request to response.",
		Buckets: prometheus.DefBuckets,
	}, []string{"method", "route"})
)

// initSeries creates the failure series at 0 before any error happens. Prometheus' rate()/increase() need two
// samples of a series: one that first appears with value 1 yields no increase, so the first errors would be invisible.
func initSeries() {
	for _, c := range []struct{ method, route, status string }{
		{"GET", "/api/v1/products/{id}", "200"},
		{"GET", "/api/v1/products/{id}", "500"},
	} {
		requestsTotal.WithLabelValues(c.method, c.route, c.status)
	}
}

type statusWriter struct {
	http.ResponseWriter
	status int
}

func (w *statusWriter) WriteHeader(code int) {
	w.status = code
	w.ResponseWriter.WriteHeader(code)
}

// metricsMiddleware counts every response by route template and status. A panic is counted as 500 and re-raised.
func metricsMiddleware(routes chi.Routes) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			start := time.Now()
			sw := &statusWriter{ResponseWriter: w, status: http.StatusOK}
			record := func() {
				route := chi.RouteContext(r.Context()).RoutePattern()
				if route == "" {
					// A middleware that answers before routing (injected faults) leaves the pattern empty:
					// ask the router which template this request would have matched.
					rctx := chi.NewRouteContext()
					if routes.Match(rctx, r.Method, r.URL.Path) {
						route = rctx.RoutePattern()
					}
				}
				if route == "" {
					route = "unmatched"
				}
				requestsTotal.WithLabelValues(r.Method, route, strconv.Itoa(sw.status)).Inc()
				requestDuration.WithLabelValues(r.Method, route).Observe(time.Since(start).Seconds())
			}
			defer func() {
				if p := recover(); p != nil {
					sw.status = http.StatusInternalServerError
					record()
					panic(p)
				}
			}()
			next.ServeHTTP(sw, r)
			record()
		})
	}
}
