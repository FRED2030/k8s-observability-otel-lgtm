"""OpenTelemetry setup shared by both services.

Every service sends all three signals (traces, metrics and logs) over OTLP to
the OpenTelemetry Collector, which routes them to Tempo, Prometheus and Loki.
Logs are also written to stdout as JSON with the trace_id, so a log line can
always be joined to its trace.
"""

import json
import logging
import os
import sys
import time

from fastapi import FastAPI, Request
from opentelemetry import metrics, trace

SERVICE = os.getenv("OTEL_SERVICE_NAME", "unknown")
ENABLED = os.getenv("OTEL_SDK_DISABLED", "false").lower() != "true"

# Latency buckets in seconds. 0.3 s is the latency SLO threshold, so it must be
# a bucket boundary for the SLO maths to be exact.
DURATION_BUCKETS = [0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0]

LOG_FIELDS = ("order_id", "item", "qty", "status", "error")


class JsonFormatter(logging.Formatter):
    """One JSON object per line, enriched with the active trace context."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "service": SERVICE,
            "msg": record.getMessage(),
        }
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            entry["trace_id"] = format(ctx.trace_id, "032x")
            entry["span_id"] = format(ctx.span_id, "016x")
        for field in LOG_FIELDS:
            if hasattr(record, field):
                entry[field] = getattr(record, field)
        return json.dumps(entry)


def setup() -> None:
    """Configure logging and, unless disabled, the OTel SDK providers."""
    stdout = logging.StreamHandler(sys.stdout)
    stdout.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [stdout]
    root.setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").disabled = True  # replaced by our own metrics + logs

    if not ENABLED:
        return

    from opentelemetry._logs import set_logger_provider
    from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
    from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create(
        {
            "service.name": SERVICE,  # becomes the Prometheus `job` label
            "deployment.environment": os.getenv("DEPLOY_ENV", "local"),
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)

    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=10_000)],
        views=[
            View(
                instrument_name="lumen.http.request.duration",
                aggregation=ExplicitBucketHistogramAggregation(DURATION_BUCKETS),
            )
        ],
    )
    metrics.set_meter_provider(meter_provider)

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
    set_logger_provider(logger_provider)
    root.addHandler(LoggingHandler(level=logging.INFO, logger_provider=logger_provider))


def instrument(app: FastAPI) -> None:
    """RED metrics (rate, errors, duration) per route, plus automatic tracing."""
    meter = metrics.get_meter("lumen")
    requests = meter.create_counter(
        "lumen.http.requests", unit="{request}", description="HTTP requests handled"
    )
    duration = meter.create_histogram(
        "lumen.http.request.duration", unit="s", description="HTTP request duration"
    )

    @app.middleware("http")
    async def record_red_metrics(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            if route != "/healthz":
                attrs = {
                    "http.route": route,
                    "http.request.method": request.method,
                    "http.response.status_code": status,
                }
                requests.add(1, attrs)
                duration.record(time.perf_counter() - start, attrs)

    if ENABLED:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz")
        HTTPXClientInstrumentor().instrument()
