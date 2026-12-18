# Module 10's bad build: inventory-api exactly as built, with its fault switch turned on inside the image, so 40% of
# stock reads answer 500. It stands in for a release with a real bug: the chart, the values and the probes are the
# same as a good release, /healthz and /readyz still answer 200, and only the customers' requests fail.
# Built by labs/m10/gitops.sh images as northstar/inventory-api:0.3.0.
# The same file builds 0.4.0 for "Your call" with ERROR_RATE=0.1: a build that fails 10% of reads.
ARG BASE=northstar/inventory-api:0.1.0
FROM ${BASE}
ARG ERROR_RATE=0.4
ENV FAULT_ENABLED=true FAULT_ERROR_RATE=${ERROR_RATE}
