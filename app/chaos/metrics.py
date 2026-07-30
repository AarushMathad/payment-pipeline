import json
import time
from pathlib import Path

class Metrics:
    def __init__(self, scenario: str, mode: str):
        self.scenario = scenario
        self.mode = mode
        self.phases_ms: dict[str, float] = {}
        self.step_count = 0
        self.success = False
        self.invariants: dict[str, bool] = {}
        self._phase_starts: dict[str, float] = {}
        self._t0 = time.monotonic()

    def begin(self, phase: str) -> None:
        self._phase_starts[phase] = time.monotonic()

    def end(self, phase: str) -> None:
        start = self._phase_starts.pop(phase)
        self.phases_ms[phase] = round((time.monotonic() - start) * 1000, 2)

    def step(self) -> None:
        self.step_count += 1

    def report(self) -> dict:
        return {
            "scenario": self.scenario,
            "mode": self.mode,
            "success": self.success,
            "total_ms": round((time.monotonic() - self._t0) * 1000, 2),
            "phases_ms": self.phases_ms,
            "step_count": self.step_count,
            "invariants": self.invariants,
        }

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(json.dumps(self.report()) + "\n")