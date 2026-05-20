import asyncio
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from groq import Groq

from email_drafter import draft_emails_batch
from job_searcher import (
    extract_profile,
    fetch_adzuna_jobs,
    fetch_arbeitnow_jobs,
    fetch_hn_jobs,
    fetch_jobicy_jobs,
    fetch_remoteok_jobs,
    fetch_remotive_jobs,
    rank_jobs,
)
from resume_parser import parse_resume
from resume_tailor import tailor_resumes_batch

_CACHE_DIR = Path(__file__).parent / ".cache"
_CACHE_TTL = 23 * 3600  # 23 hours — safely under the 24-hour quota reset window


def _cache_key(resume_text: str, location: str, n: int) -> str:
    return hashlib.sha256(f"{resume_text}|{location}|{n}".encode()).hexdigest()[:20]


def _cache_load(key: str) -> list | None:
    path = _CACHE_DIR / f"{key}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - data.get("ts", 0) < _CACHE_TTL:
            return data["results"]
    except Exception:
        pass
    return None


def _cache_save(key: str, results: list) -> None:
    _CACHE_DIR.mkdir(exist_ok=True)
    (_CACHE_DIR / f"{key}.json").write_text(
        json.dumps({"ts": time.time(), "results": results}), encoding="utf-8"
    )

app = FastAPI(title="JobFinder")

_STATIC = Path(__file__).parent / "static"


@app.get("/", response_class=HTMLResponse)
async def root():
    return (_STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/quota")
async def quota():
    import _quota
    return _quota.status()


@app.post("/upload")
async def upload(
    file: UploadFile = File(...),
    name: str = Form(...),
    jobs: int = Form(default=5),
    location: str = Form(default="India"),
    force: str = Form(default="false"),
):
    async def generate():
        def sse(data: dict) -> str:
            return f"data: {json.dumps(data)}\n\n"

        tmp_path: str | None = None

        try:
            suffix = Path(file.filename or "").suffix.lower()
            if suffix not in (".pdf", ".docx", ".txt"):
                yield sse({"type": "error", "message": f"Unsupported file type '{suffix}'. Use PDF, DOCX, or TXT."})
                return

            api_key = os.environ.get("GROQ_API_KEY")
            if not api_key:
                yield sse({"type": "error", "message": "GROQ_API_KEY is not set on the server."})
                return

            client = Groq(api_key=api_key)
            loop = asyncio.get_running_loop()
            n = max(1, min(jobs, 10))

            # ── 1. Parse resume ──────────────────────────────────────────
            yield sse({"type": "status", "message": "Parsing resume..."})

            contents = await file.read()
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(contents)
                tmp_path = tmp.name

            resume_text = await loop.run_in_executor(None, parse_resume, tmp_path)

            # ── Cache check ──────────────────────────────────────────────
            cache_key = _cache_key(resume_text, location, n)
            cached = None if force == "true" else _cache_load(cache_key)
            if cached is not None:
                yield sse({"type": "status", "message": "Loaded from cache — no API quota used."})
                yield sse({"type": "result", "jobs": cached})
                return

            # ── 2. Profile extraction  [API call 1] ──────────────────────
            yield sse({"type": "status", "message": "Extracting your profile with Gemini..."})
            profile = await loop.run_in_executor(None, extract_profile, resume_text, client)

            slug = profile.get("slug", "python")
            keywords: list[str] = profile.get("keywords", ["software", "engineer"])
            keywords_str = " ".join(keywords[:4])

            # ── 3. Parallel fetches from 5 sources ───────────────────────
            yield sse({"type": "status", "message": f"Searching jobs in {location} across 6 sources..."})

            fetched = await asyncio.gather(
                loop.run_in_executor(None, fetch_remoteok_jobs, slug),
                loop.run_in_executor(None, fetch_arbeitnow_jobs, keywords_str, location),
                loop.run_in_executor(None, fetch_hn_jobs, keywords, location),
                loop.run_in_executor(None, fetch_jobicy_jobs, keywords, location),
                loop.run_in_executor(None, fetch_remotive_jobs, keywords, location),
                loop.run_in_executor(None, fetch_adzuna_jobs, keywords, location),
            )
            all_jobs = fetched[0] + fetched[1] + fetched[2] + fetched[3] + fetched[4] + fetched[5]

            source_summary = (
                f"RemoteOK {len(fetched[0])} · Arbeitnow {len(fetched[1])} · "
                f"HN {len(fetched[2])} · Jobicy {len(fetched[3])} · Remotive {len(fetched[4])} · "
                f"Adzuna {len(fetched[5])}"
            )
            yield sse({"type": "status", "message": f"Collected {len(all_jobs)} listings — {source_summary}"})

            # ── 4. Rank with Gemini  [API call 2] ───────────────────────
            yield sse({"type": "status", "message": f"Ranking {len(all_jobs)} listings for {location}..."})
            ranked = await loop.run_in_executor(
                None, rank_jobs, resume_text, all_jobs, n, client, location
            )

            if not ranked:
                yield sse({"type": "error", "message": "No matching jobs found. Check your internet connection or try a different resume."})
                return

            # ── 5. Batch tailor all resumes  [API call 3] ────────────────
            yield sse({"type": "status", "message": f"Tailoring resume for {len(ranked)} jobs in one go..."})
            try:
                tailored_list = await loop.run_in_executor(
                    None, tailor_resumes_batch, resume_text, ranked, name, client, location
                )
            except Exception as exc:
                tailored_list = [f"[Could not tailor resume: {exc}]"] * len(ranked)

            # ── 6. Batch draft all emails  [API call 4] ──────────────────
            yield sse({"type": "status", "message": f"Drafting emails for {len(ranked)} jobs in one go..."})
            try:
                email_list = await loop.run_in_executor(
                    None, draft_emails_batch, resume_text, ranked, name, client, location
                )
            except Exception as exc:
                email_list = [f"[Could not draft email: {exc}]"] * len(ranked)

            # ── 7. Build results ─────────────────────────────────────────
            results = []
            for i, job in enumerate(ranked):
                results.append({
                    "title": job.title,
                    "company": job.company,
                    "location": job.location,
                    "salary": job.salary,
                    "source": job.source,
                    "url": job.url,
                    "tags": job.tags,
                    "score": job.score,
                    "rationale": job.rationale,
                    "tailored_resume": tailored_list[i] if i < len(tailored_list) else "",
                    "email": email_list[i] if i < len(email_list) else "",
                })

            _cache_save(cache_key, results)
            yield sse({"type": "result", "jobs": results})

        except Exception as exc:
            yield sse({"type": "error", "message": str(exc)})

        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
