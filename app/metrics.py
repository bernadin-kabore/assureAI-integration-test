from prometheus_client import Counter, Histogram

PAYMENTS_TOTAL = Counter("shop_payments_total", "Payment attempts at checkout", ["outcome"])
HTTP_REQUESTS = Counter("shop_http_requests_total", "HTTP requests", ["method", "status"])
HTTP_LATENCY = Histogram("shop_http_request_duration_seconds", "HTTP latency", ["method"])
