package handler_test

import (
	"net/http/httptest"
	"strings"
	"testing"
)

func TestMetricsCountSuccessAndFailureByRouteTemplate(t *testing.T) {
	r := setup(t)
	for _, c := range []struct{ method, path, body string }{
		{"GET", "/api/v1/products/PROD-001", ""},
		{"GET", "/api/v1/products/NOPE", ""},
	} {
		r.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(c.method, c.path, strings.NewReader(c.body)))
	}
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil))
	out := w.Body.String()
	for _, want := range []string{
		`http_requests_total{method="GET",route="/api/v1/products/{id}",status="200"}`,
		`http_requests_total{method="GET",route="/api/v1/products/{id}",status="404"}`,
		`http_request_duration_seconds_count{method="GET",route="/api/v1/products/{id}"}`,
	} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %s in /metrics", want)
		}
	}
}
