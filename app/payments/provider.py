"""MOCK external payment provider. Never integrates with a real payment network.

Behaves like common card APIs: supports idempotency keys (a repeated key returns
the original charge instead of charging again) and can be scripted to fail.
"""

import itertools
import threading
import time


class ProviderTimeout(Exception):
    """Transient: the request may or may not have been processed."""


class ProviderUnavailable(Exception):
    """Transient: the provider rejected the request before processing."""


class CardDeclined(Exception):
    """Permanent: must not be retried."""


class SimulatedCrash(BaseException):
    """Test-only: the worker process died right after the provider call returned."""


class MockPaymentProvider:
    def __init__(self):
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self.charges: list[dict] = []  # successful charges
        self.attempts = 0
        self._by_key: dict[str, dict] = {}
        self._script: list[str] = []
        self.latency_seconds = 0.0

    def script(self, outcomes: list[str]) -> None:
        """Outcomes: ok | timeout | unavailable | declined | charge_then_timeout | charge_then_crash."""
        self._script = list(outcomes)

    def _next(self) -> str:
        with self._lock:
            return self._script.pop(0) if self._script else "ok"

    def charge(self, order_id: int, amount_cents: int, idempotency_key: str | None = None) -> dict:
        with self._lock:
            self.attempts += 1
            if idempotency_key and idempotency_key in self._by_key:
                return self._by_key[idempotency_key]
        outcome = self._next()
        if self.latency_seconds:
            time.sleep(self.latency_seconds)
        if outcome == "timeout":
            raise ProviderTimeout("provider timed out")
        if outcome == "unavailable":
            raise ProviderUnavailable("provider unavailable")
        if outcome == "declined":
            raise CardDeclined("card declined")
        with self._lock:
            charge = {"id": f"ch_{next(self._ids)}", "order_id": order_id, "amount_cents": amount_cents}
            self.charges.append(charge)
            if idempotency_key:
                self._by_key[idempotency_key] = charge
        if outcome == "charge_then_timeout":
            raise ProviderTimeout("provider timed out after processing")
        if outcome == "charge_then_crash":
            raise SimulatedCrash()
        return charge

    def charge_for_key(self, idempotency_key: str) -> dict | None:
        """The charge made under this idempotency key, if the provider processed one."""
        with self._lock:
            return self._by_key.get(idempotency_key)

    def successful_charges_for(self, order_id: int) -> int:
        with self._lock:
            return sum(1 for c in self.charges if c["order_id"] == order_id)


provider = MockPaymentProvider()
