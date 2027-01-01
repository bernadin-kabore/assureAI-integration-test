from prometheus_client import Counter, Histogram

PAYMENTS_TOTAL = Counter("shop_payments_total", "Payment attempts at checkout", ["outcome"])
HTTP_REQUESTS = Counter("shop_http_requests_total", "HTTP requests", ["method", "status"])
HTTP_LATENCY = Histogram("shop_http_request_duration_seconds", "HTTP latency", ["method"])

# Runtime signals named by AssureAI's behavioral contract for payments (CHG-1007). Canary analysis requires
# both to stay at zero in the canary cohort; an unlabelled counter is exported at 0 from start-up.
DUPLICATE_CHARGES = Counter(
    "payments_duplicate_charge",
    "Successful charges for an order that had already been charged",
)
RECONCILIATION_MISMATCHES = Counter(
    "payments_reconciliation_mismatch",
    "Payment attempts whose recorded outcome disagrees with the payment provider",
)
