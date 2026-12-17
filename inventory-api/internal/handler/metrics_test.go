package handler_test

import (
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/schoolofdevops/northstar/inventory-api/internal/faults"
	"github.com/schoolofdevops/northstar/inventory-api/internal/handler"
	"github.com/schoolofdevops/northstar/inventory-api/internal/store"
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

// Injected faults answer before chi routes the request. They must still be counted under the route template,
// or an objective selecting on route cannot see them.
func TestInjectedFaultIsCountedUnderRouteTemplate(t *testing.T) {
	s, err := store.LoadFromFile("../../testdata/products.json")
	if err != nil {
		t.Fatalf("failed to load store: %v", err)
	}
	fe := faults.NewEngine(faults.Config{Enabled: true, ErrorRate: 1})
	r := handler.New(s, fe)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest("GET", "/api/v1/products/PROD-777", nil))
	if w.Code != 500 {
		t.Fatalf("expected injected 500, got %d", w.Code)
	}
	// /metrics is not exempt from fault injection: turn faults off before reading it.
	fe.Clear()
	w = httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil))
	out := w.Body.String()
	want := `http_requests_total{method="GET",route="/api/v1/products/{id}",status="500"}`
	if !strings.Contains(out, want) {
		t.Errorf("missing %s in /metrics (injected fault not under its route template)", want)
	}
	if strings.Contains(out, `route="/api/v1/products/PROD-777"`) {
		t.Errorf("raw path used as route label")
	}
}

// While faults are on, /metrics must still answer, and the 5xx series must exist at 0 before the first error.
func TestMetricsAnsweredDuringFaultsAndErrorSeriesPreexists(t *testing.T) {
	s, err := store.LoadFromFile("../../testdata/products.json")
	if err != nil {
		t.Fatalf("failed to load store: %v", err)
	}
	fe := faults.NewEngine(faults.Config{Enabled: true, ErrorRate: 1})
	r := handler.New(s, fe)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil)) // faults still ON
	if w.Code != 200 {
		t.Fatalf("/metrics answered %d during a fault", w.Code)
	}
	want := `http_requests_total{method="GET",route="/api/v1/products/{id}",status="500"}`
	if !strings.Contains(w.Body.String(), want) {
		t.Errorf("missing %s before any error", want)
	}
}
