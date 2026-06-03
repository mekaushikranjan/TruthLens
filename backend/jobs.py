"""Background job queue for large claim batches (up to 500+)."""

import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from verifier import process_claims_flow

log = logging.getLogger("truthlens.jobs")

MAX_CLAIMS = int(os.getenv("MAX_CLAIMS", "500"))

JobStatus = Literal["queued", "extracting", "running", "completed", "failed"]


@dataclass
class Job:
    id: str
    status: JobStatus = "queued"
    total: int = 0
    completed: int = 0
    verified: int = 0
    inaccurate: int = 0
    false: int = 0
    results: list[dict] = field(default_factory=list)
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    ai_provider: str = ""
    current_claim_index: int = 0  # 1-based while processing
    phase: str = ""  # "claim" | "searching" | "verifying" | "result" | ""

    def progress_pct(self) -> float:
        if self.total == 0:
            return 0.0
        return round(100.0 * self.completed / self.total, 1)

    def to_dict(self, include_results: bool = True) -> dict:
        out = {
            "job_id": self.id,
            "status": self.status,
            "total": self.total,
            "completed": self.completed,
            "progress_pct": self.progress_pct(),
            "verified": self.verified,
            "inaccurate": self.inaccurate,
            "false": self.false,
            "error": self.error,
            "ai_provider": self.ai_provider,
            "current_claim_index": self.current_claim_index,
            "phase": self.phase,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }
        if include_results:
            out["results"] = self.results
        return out


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self, total: int = 0) -> Job:
        job = Job(id=str(uuid.uuid4()), total=total, status="queued")
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def _apply_result(self, job: Job, result: dict) -> None:
        job.results.append(result)
        job.completed += 1
        v = result.get("verdict")
        if v == "Verified":
            job.verified += 1
        elif v == "Inaccurate":
            job.inaccurate += 1
        elif v == "False":
            job.false += 1

    def run_claims(self, job_id: str, claims: list[str]) -> None:
        job = self.get(job_id)
        if not job:
            return

        claims = [c.strip() for c in claims if c and c.strip()][:MAX_CLAIMS]
        job.total = len(claims)
        job.status = "running"

        try:
            from ai_client import active_provider

            job.ai_provider = active_provider()
        except Exception:
            job.ai_provider = "unknown"

        try:
            def _on_step(phase: str, claim_num: int, _data) -> None:
                log.info(
                    "job %s claim %s/%s phase=%s",
                    job.id[:8],
                    claim_num,
                    job.total,
                    phase,
                )
                with self._lock:
                    job.current_claim_index = claim_num
                    job.phase = phase

            def _on_result(result: dict, claim_num: int) -> None:
                log.info(
                    "job %s claim %s/%s verdict=%s",
                    job.id[:8],
                    claim_num,
                    job.total,
                    result.get("verdict"),
                )
                with self._lock:
                    job.current_claim_index = claim_num
                    job.phase = "result"
                    self._apply_result(job, result)

            process_claims_flow(claims, on_step=_on_step, on_result=_on_result)

            with self._lock:
                job.current_claim_index = 0
                job.phase = ""
            job.status = "completed"
            job.finished_at = time.time()
        except Exception as e:
            job.status = "failed"
            job.error = str(e)
            job.finished_at = time.time()


store = JobStore()


def start_claims_job(claims: list[str]) -> Job:
    job = store.create(total=0)

    def _worker() -> None:
        store.run_claims(job.id, claims)

    threading.Thread(target=_worker, daemon=True).start()
    return job


def start_pdf_job(pdf_bytes: bytes) -> Job:
    job = store.create(total=0)
    job.status = "extracting"

    def _worker() -> None:
        try:
            from extractor import extract_claims

            claims = extract_claims(pdf_bytes)
            if not claims:
                job.status = "failed"
                job.error = "No verifiable claims found in this document."
                job.finished_at = time.time()
                return
            store.run_claims(job.id, claims)
        except Exception as e:
            job.status = "failed"
            job.error = str(e)
            job.finished_at = time.time()

    threading.Thread(target=_worker, daemon=True).start()
    return job
