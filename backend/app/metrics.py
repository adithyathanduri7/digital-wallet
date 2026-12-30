"""Minimal thread-safe Prometheus text-format counters."""

from collections import Counter
from threading import Lock


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: dict[str, Counter[tuple[str, ...]]] = {
            "wallet_http_requests_total": Counter(),
            "wallet_transfers_total": Counter(),
            "wallet_reconciliation_runs_total": Counter(),
            "wallet_webhook_deliveries_total": Counter(),
        }

    def inc(self, name: str, **labels: str) -> None:
        with self._lock:
            self._counters[name][tuple(sorted(labels.items()))] += 1

    def render(self) -> str:
        lines = []
        with self._lock:
            for name, series in self._counters.items():
                lines.append(f"# TYPE {name} counter")
                for label_items, value in sorted(series.items()):
                    if label_items:
                        pairs = []
                        for key, val in label_items:
                            escaped = val.replace("\\", "\\\\").replace('"', '\\"')
                            pairs.append(f'{key}="{escaped}"')
                        lines.append(f"{name}{{{','.join(pairs)}}} {value}")
                    else:
                        lines.append(f"{name} {value}")
        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()
