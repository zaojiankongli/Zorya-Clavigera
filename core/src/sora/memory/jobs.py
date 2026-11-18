from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

JobHandler = Callable[[float], Awaitable[dict]]


@dataclass
class Job:
    name: str
    interval_s: float
    handler: JobHandler
    last_run: float | None = None
    running: bool = False
    last_error: str = ""


@dataclass
class JobResult:
    name: str
    ran: bool
    detail: dict = field(default_factory=dict)
    error: str = ""


class JobScheduler:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}

    def register(self, name: str, interval_s: float, handler: JobHandler) -> None:
        if interval_s <= 0:
            raise ValueError("interval must be positive")
        if name in self._jobs:
            raise ValueError(f"job already registered: {name}")
        self._jobs[name] = Job(name=name, interval_s=interval_s, handler=handler)

    async def run_due(self, now: float) -> list[JobResult]:
        results: list[JobResult] = []
        for job in list(self._jobs.values()):
            if job.running:
                continue
            if job.last_run is not None and now - job.last_run < job.interval_s:
                continue
            job.running = True
            try:
                detail = await job.handler(now)
            except Exception as exc:  # noqa: BLE001 - a job failure must not stop the loop
                job.last_error = str(exc)
                results.append(JobResult(name=job.name, ran=False, error=str(exc)))
            else:
                job.last_run = now
                job.last_error = ""
                results.append(JobResult(name=job.name, ran=True, detail=detail))
            finally:
                job.running = False
        return results

    def status(self) -> dict:
        return {
            "jobs": [
                {
                    "name": job.name,
                    "interval_s": job.interval_s,
                    "last_run": job.last_run,
                    "running": job.running,
                    "last_error": job.last_error,
                }
                for job in self._jobs.values()
            ]
        }

    async def wait_idle(self) -> None:
        while any(job.running for job in self._jobs.values()):
            await asyncio.sleep(0)