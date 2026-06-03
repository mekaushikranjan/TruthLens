import os

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from ai_client import active_provider, active_verify_provider
from extractor import extract_claims
from jobs import MAX_CLAIMS, store, start_claims_job, start_pdf_job
from verifier import verify_claims

load_dotenv()

SYNC_MAX = int(os.getenv("SYNC_MAX_CLAIMS", "15"))

app = FastAPI(title="TruthLens API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ClaimsRequest(BaseModel):
    claims: list[str] = Field(..., min_length=1)


class JobClaimsRequest(BaseModel):
    claims: list[str] = Field(..., min_length=1, max_length=500)


def _summary_from_results(results: list[dict]) -> dict:
    verified = sum(1 for r in results if r.get("verdict") == "Verified")
    inaccurate = sum(1 for r in results if r.get("verdict") == "Inaccurate")
    false_count = sum(1 for r in results if r.get("verdict") == "False")
    return {
        "total": len(results),
        "verified": verified,
        "inaccurate": inaccurate,
        "false": false_count,
        "results": results,
    }


def _run_factcheck_sync(claims: list[str]) -> dict:
    claims = [c.strip() for c in claims if c and c.strip()][:SYNC_MAX]
    if not claims:
        raise HTTPException(status_code=422, detail="No claims to verify.")
    results = verify_claims(claims)
    out = _summary_from_results(results)
    out["ai_provider"] = active_provider()
    out["verify_ai_provider"] = active_verify_provider()
    return out


# --- Background jobs (recommended for 10–500 claims) ---


@app.post("/api/jobs")
async def create_job_from_pdf(file: UploadFile = File(...)):
    """Start a background job from PDF. Poll GET /api/jobs/{job_id}."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")
    contents = await file.read()
    if len(contents) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large. Max 10MB.")
    job = start_pdf_job(contents)
    return {
        "job_id": job.id,
        "status": job.status,
        "message": "Job queued. Poll GET /api/jobs/{job_id} for progress.",
        "max_claims": MAX_CLAIMS,
    }


@app.post("/api/jobs/claims")
async def create_job_claims(body: JobClaimsRequest):
    """Start job from JSON claims list (alias)."""
    if len(body.claims) > MAX_CLAIMS:
        raise HTTPException(
            status_code=400,
            detail=f"Too many claims. Max {MAX_CLAIMS} per job.",
        )
    job = start_claims_job(body.claims)
    return {
        "job_id": job.id,
        "status": job.status,
        "total": min(len(body.claims), MAX_CLAIMS),
        "max_claims": MAX_CLAIMS,
    }


@app.get("/api/jobs/{job_id}")
def get_job(
    job_id: str,
    results_offset: int = 0,
    results_limit: int = 100,
    include_results: bool = True,
):
    """Poll job status. Pass include_results=false for lightweight status-only polls."""
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    data = job.to_dict(include_results=False)
    total_results = len(job.results)
    if include_results:
        end = min(results_offset + results_limit, total_results)
        data["results"] = job.results[results_offset:end]
        data["results_offset"] = results_offset
        data["results_returned"] = end - results_offset
    else:
        data["results"] = []
        data["results_offset"] = results_offset
        data["results_returned"] = 0
    data["results_total"] = total_results
    return data


# --- Legacy sync endpoints (small batches only) ---


@app.post("/api/factcheck")
async def factcheck(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")

    contents = await file.read()
    if len(contents) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large. Max 10MB.")

    try:
        claims = extract_claims(contents)
    except Exception as e:
        err = str(e)
        if "rate limit" in err.lower() or "429" in err:
            raise HTTPException(
                status_code=429,
                detail="AI rate limit exceeded. Use POST /api/jobs for background processing.",
            ) from e
        raise HTTPException(status_code=500, detail=f"Claim extraction failed: {err}") from e

    if not claims:
        raise HTTPException(status_code=422, detail="No verifiable claims found.")

    if len(claims) > SYNC_MAX:
        job = start_pdf_job(contents)
        raise HTTPException(
            status_code=202,
            detail={
                "message": f"Document has {len(claims)} claims. Use background job.",
                "job_id": job.id,
                "poll_url": f"/api/jobs/{job.id}",
            },
        )

    return _run_factcheck_sync(claims)


@app.post("/api/factcheck/claims")
async def factcheck_claims(body: ClaimsRequest):
    if len(body.claims) > SYNC_MAX:
        job = start_claims_job(body.claims)
        return {
            "job_id": job.id,
            "status": job.status,
            "message": "Large batch — use GET /api/jobs/{job_id} to poll.",
            "poll_url": f"/api/jobs/{job.id}",
        }
    try:
        return _run_factcheck_sync(body.claims)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/")
def root():
    try:
        provider = active_provider()
    except RuntimeError:
        provider = "none"
    return {
        "status": "TruthLens API is running.",
        "ai_provider": provider,
        "max_claims_per_job": MAX_CLAIMS,
        "claim_flow": "sequential (web search → AI verify per claim)",
        "sync_max_claims": SYNC_MAX,
        "endpoints": {
            "create_job": "POST /api/jobs",
            "poll_job": "GET /api/jobs/{job_id}",
        },
    }
