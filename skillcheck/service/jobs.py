"""Background jobs: checks, imports, improvements and pipeline runs run off the request thread and report
progress as events tagged with their job id."""
from __future__ import annotations

import sys
import threading
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from .protocol import ApiError, Channel
from .store import new_id, now


@dataclass
class Job:
    id: str
    kind: str
    title: str
    subject: str                      # what it works on, e.g. a skill id
    channel: Channel
    status: str = "running"           # running | done | error | cancelled
    started_at: str = field(default_factory=now)
    finished_at: str = ""
    error: str = ""
    result: Any = None
    progress: dict = field(default_factory=dict)
    cancel: threading.Event = field(default_factory=threading.Event)
    claims: tuple[str, ...] = ()      # skills this job holds; no other job may take them

    def emit(self, event: str, data: dict | None = None) -> None:
        self.channel.event(event, {"job": self.id, "subject": self.subject, **(data or {})})

    def step(self, text: str, **extra: Any) -> None:
        """A human-readable progress line for the job's activity log."""
        self.progress = {"text": text, **extra}
        self.emit("job.progress", self.progress)

    def cancelled(self) -> bool:
        return self.cancel.is_set()

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "subject": self.subject,
                "status": self.status, "started_at": self.started_at, "finished_at": self.finished_at,
                "error": self.error, "progress": self.progress, "claims": list(self.claims)}


class Jobs:
    def __init__(self, channel: Channel) -> None:
        self.channel = channel
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def start(self, kind: str, title: str, subject: str, work: Callable[[Job], Any],
              claims: tuple[str, ...] | list[str] = ()) -> Job:
        job = Job(id=new_id("job"), kind=kind, title=title, subject=subject, channel=self.channel,
                  claims=tuple(claims))
        with self._lock:
            self._refuse_taken(job.claims)
            self._jobs[job.id] = job
        job.emit("job.started", job.view())

        def runner() -> None:
            try:
                job.result = work(job)
                job.status = "cancelled" if job.cancelled() else "done"
            except ApiError as e:            # a job stopped by its cancel ends cancelled, not failed
                job.status, job.error = ("cancelled", "") if job.cancelled() else ("error", str(e))
            except Exception as e:  # noqa: BLE001 - a failed job is reported, never fatal to the engine
                traceback.print_exc(file=sys.stderr)
                job.status, job.error = "error", f"{type(e).__name__}: {e}"
            job.finished_at = now()
            job.emit("job.finished", {**job.view(), "result": job.result})

        threading.Thread(target=runner, name=f"job-{job.id}", daemon=True).start()
        return job

    def claim_more(self, job: Job, claims: list[str]) -> None:
        """Add claims to a running job that learns what it works on only once it has started (an import finds
        its skills by reading the source). All are taken, or none."""
        with self._lock:
            self._refuse_taken(claims, besides=job)
            job.claims = job.claims + tuple(c for c in claims if c not in job.claims)

    def _refuse_taken(self, claims, besides: Job | None = None) -> None:
        if self._claimed(besides) & set(claims):
            raise ApiError("Already being worked on by another job. Wait for it to finish, or cancel it.")

    def _claimed(self, besides: Job | None = None) -> set[str]:
        return {c for j in self._jobs.values() if j.status == "running" and j is not besides for c in j.claims}

    def busy(self, skill_id: str) -> bool:
        with self._lock:
            return skill_id in self._claimed()

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if not job:
            raise ApiError(f"No such job: {job_id}")
        return job

    def list(self) -> list[dict]:
        with self._lock:
            return [j.view() for j in self._jobs.values()]

    def cancel(self, job_id: str) -> dict:
        job = self.get(job_id)
        job.cancel.set()
        return job.view()

    def wait_all(self, timeout: float = 5.0) -> None:
        for t in [t for t in threading.enumerate() if t.name.startswith("job-")]:
            t.join(timeout)
