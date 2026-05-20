import html
import json
import os
import re
from dataclasses import dataclass, field

import requests
from groq import Groq

# Adzuna location slug mapping for Indian cities
_ADZUNA_WHERE = {
    "india": "",
    "bangalore": "bangalore",
    "mumbai": "mumbai",
    "delhi/ncr": "delhi",
    "hyderabad": "hyderabad",
    "pune": "pune",
    "chennai": "chennai",
    "kolkata": "kolkata",
    "remote (india ok)": "",
}

_MODEL = "llama-3.3-70b-versatile"


@dataclass
class Job:
    title: str
    company: str
    url: str
    description: str
    source: str
    tags: list[str] = field(default_factory=list)
    location: str = "Remote"
    salary: str = ""
    score: float = 0.0
    rationale: str = ""


def _strip_html(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def _parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def _chat(client: Groq, prompt: str, temperature: float = 0.1, max_tokens: int = 512) -> str:
    import _quota
    completion = client.chat.completions.create(
        model=_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=temperature,
        max_tokens=max_tokens,
    )
    if completion.usage:
        _quota.record(completion.usage.total_tokens)
    return completion.choices[0].message.content or ""


def extract_profile(resume_text: str, client: Groq) -> dict:
    text = _chat(
        client,
        f"""You are a resume parser. Extract key profile information as JSON.

Extract from this resume and return ONLY valid JSON (no markdown):
{{
  "title": "<most recent or target job title>",
  "skills": ["<top 8 technical skills>"],
  "experience_level": "<Junior|Mid|Senior|Lead>",
  "keywords": ["<6-8 lowercase search keywords>"],
  "slug": "<single best RemoteOK tag, e.g. python, javascript, react, devops, data>"
}}

RESUME:
{resume_text}""",
        temperature=0.1,
        max_tokens=512,
    )
    try:
        return _parse_json(text)
    except (json.JSONDecodeError, IndexError):
        return {
            "title": "Software Engineer",
            "skills": ["python"],
            "experience_level": "Mid",
            "keywords": ["software", "engineer"],
            "slug": "python",
        }


def fetch_remoteok_jobs(slug: str) -> list[Job]:
    try:
        resp = requests.get(
            f"https://remoteok.com/api?tag={slug}",
            headers={"User-Agent": "JobFinder/1.0"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        jobs = []
        for item in data:
            if not isinstance(item, dict) or "position" not in item:
                continue
            url = item.get("apply_url") or item.get("url", "")
            jobs.append(
                Job(
                    title=item.get("position", "Unknown Role"),
                    company=item.get("company", "Unknown Company"),
                    url=url,
                    description=_strip_html(item.get("description", ""))[:2000],
                    source="RemoteOK",
                    tags=item.get("tags", []),
                    location="Remote",
                )
            )
        return jobs[:20]
    except Exception:
        return []


def fetch_arbeitnow_jobs(keywords: str, location: str = "India") -> list[Job]:
    try:
        # Do NOT include location in search — Arbeitnow is EU-focused and adding
        # "India" / city names causes 0 results. Let AI rank by location instead.
        resp = requests.get(
            "https://www.arbeitnow.com/api/job-board-api",
            params={"search": keywords},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        jobs = []
        for item in data.get("data", []):
            jobs.append(
                Job(
                    title=item.get("title", "Unknown Role"),
                    company=item.get("company_name", "Unknown Company"),
                    url=item.get("url", ""),
                    description=_strip_html(item.get("description", ""))[:2000],
                    source="Arbeitnow",
                    tags=item.get("tags", []),
                    location=item.get("location", location),
                )
            )
        return jobs[:20]
    except Exception:
        return []


def fetch_hn_jobs(keywords: list[str], location: str = "India") -> list[Job]:
    try:
        search_resp = requests.get(
            "https://hn.algolia.com/api/v1/search",
            params={
                "query": "Ask HN: Who is hiring?",
                "tags": "story",
                "hitsPerPage": 5,
            },
            timeout=15,
        )
        search_resp.raise_for_status()
        hits = search_resp.json().get("hits", [])
        if not hits:
            return []

        story_id = hits[0]["objectID"]

        search_terms = keywords[:3] + ([location] if location else [])
        kw_query = " ".join(search_terms)
        comments_resp = requests.get(
            "https://hn.algolia.com/api/v1/search",
            params={
                "query": kw_query,
                "tags": f"comment,story_{story_id}",
                "hitsPerPage": 30,
            },
            timeout=15,
        )
        comments_resp.raise_for_status()
        comments = comments_resp.json().get("hits", [])

        jobs = []
        for comment in comments:
            text = comment.get("comment_text", "")
            if not text or len(text) < 80:
                continue

            clean = _strip_html(text)
            first_line = clean.split("\n")[0][:300]
            parts = [p.strip() for p in first_line.split("|")]

            company = parts[0] if parts else "HN Company"
            title = parts[1] if len(parts) > 1 else "Software Engineer"

            item_id = comment.get("objectID", "")
            jobs.append(
                Job(
                    title=title[:100],
                    company=company[:100],
                    url=f"https://news.ycombinator.com/item?id={item_id}",
                    description=clean[:2000],
                    source="HN Hiring",
                    tags=[],
                    location="See posting",
                )
            )
        return jobs[:20]
    except Exception:
        return []


def fetch_jobicy_jobs(keywords: list[str], location: str = "India") -> list[Job]:
    """Jobicy — free remote job API. Geo filter omitted: 'india' is not a valid
    Jobicy geo slug and returns 0 results. AI ranking handles location preference."""
    try:
        tag = keywords[0] if keywords else "developer"
        resp = requests.get(
            "https://jobicy.com/api/v2/remote-jobs",
            params={"count": 20, "tag": tag},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        jobs = []
        for item in data.get("jobs", []):
            salary = ""
            s_min = item.get("annualSalaryMin")
            s_max = item.get("annualSalaryMax")
            currency = item.get("salaryCurrency", "")
            if s_min and s_max:
                try:
                    salary = f"{currency} {int(s_min):,} – {int(s_max):,} /yr"
                except (ValueError, TypeError):
                    salary = f"{s_min} – {s_max} /yr"
            elif s_min:
                try:
                    salary = f"{currency} {int(s_min):,}+ /yr"
                except (ValueError, TypeError):
                    pass

            industry = item.get("jobIndustry") or []
            job_type = item.get("jobType") or []
            tags = (industry if isinstance(industry, list) else [industry]) + \
                   (job_type if isinstance(job_type, list) else [job_type])

            jobs.append(
                Job(
                    title=item.get("jobTitle", "Unknown Role"),
                    company=item.get("companyName", "Unknown Company"),
                    url=item.get("url", ""),
                    description=_strip_html(item.get("jobDescription", ""))[:2000],
                    source="Jobicy",
                    tags=[t for t in tags if t],
                    location=item.get("jobGeo", "India"),
                    salary=salary,
                )
            )
        return jobs[:15]
    except Exception:
        return []


def fetch_remotive_jobs(keywords: list[str], location: str = "India") -> list[Job]:
    """Remotive — free remote jobs API. Excludes postings that are explicitly
    US/Europe-only; everything else (worldwide, India, Asia, unspecified) is included."""
    try:
        search = " ".join(keywords[:3])
        resp = requests.get(
            "https://remotive.com/api/remote-jobs",
            params={"search": search, "limit": 50},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        exclude = {"us only", "usa only", "only us", "united states only",
                   "europe only", "eu only", "uk only", "canada only",
                   "north america only", "latin america only"}

        jobs = []
        for item in data.get("jobs", []):
            candidate_loc = item.get("candidate_required_location", "").lower()
            if any(ex in candidate_loc for ex in exclude):
                continue

            jobs.append(
                Job(
                    title=item.get("title", "Unknown Role"),
                    company=item.get("company_name", "Unknown Company"),
                    url=item.get("url", ""),
                    description=_strip_html(item.get("description", ""))[:2000],
                    source="Remotive",
                    tags=item.get("tags", []),
                    location=item.get("candidate_required_location") or "Remote / Worldwide",
                    salary=item.get("salary", ""),
                )
            )
        return jobs[:20]
    except Exception:
        return []


def fetch_adzuna_jobs(keywords: list[str], location: str = "India") -> list[Job]:
    """Adzuna India — real Indian job postings with city-level filtering.
    Skipped silently if ADZUNA_APP_ID / ADZUNA_APP_KEY env vars are not set."""
    app_id = os.environ.get("ADZUNA_APP_ID")
    app_key = os.environ.get("ADZUNA_APP_KEY")
    print(f"[Adzuna] app_id={'SET' if app_id else 'MISSING'} app_key={'SET' if app_key else 'MISSING'}")
    if not app_id or not app_key:
        return []

    try:
        where = _ADZUNA_WHERE.get(location.lower(), "")
        clean = [k for k in keywords if k.replace("-", "").isalpha() and len(k) <= 15]
        what = " ".join(clean[:2]) if clean else keywords[0]
        params = {
            "app_id": app_id,
            "app_key": app_key,
            "results_per_page": 20,
            "what": what,
            "content-type": "application/json",
        }
        if where:
            params["where"] = where

        resp = requests.get(
            "https://api.adzuna.com/v1/api/jobs/in/search/1",
            params=params,
            timeout=15,
        )
        print(f"[Adzuna] requesting what={params['what']!r} where={params.get('where','none')}")
        resp.raise_for_status()
        data = resp.json()
        print(f"[Adzuna] API count={data.get('count', 'N/A')} results={len(data.get('results', []))}")

        jobs = []
        for item in data.get("results", []):
            salary = ""
            s_min = item.get("salary_min")
            s_max = item.get("salary_max")
            if s_min and s_max:
                try:
                    salary = f"₹ {int(s_min):,} – {int(s_max):,} /yr"
                except (ValueError, TypeError):
                    pass

            jobs.append(
                Job(
                    title=item.get("title", "Unknown Role"),
                    company=item.get("company", {}).get("display_name", "Unknown Company"),
                    url=item.get("redirect_url", ""),
                    description=_strip_html(item.get("description", ""))[:2000],
                    source="Adzuna",
                    tags=[item.get("category", {}).get("label", "")],
                    location=item.get("location", {}).get("display_name", location),
                    salary=salary,
                )
            )
        print(f"[Adzuna] fetched {len(jobs)} jobs")
        return jobs[:20]
    except Exception as e:
        print(f"[Adzuna] ERROR: {e}")
        return []


# Locations that mean "open to India / worldwide"
_REMOTE_SIGNALS = frozenset({
    "remote", "worldwide", "anywhere", "global", "india", "asia", "apac",
    "see posting", "americas, europe, asia",
})

# Locations that mean "you must physically be here" (not India)
_EXCLUDE_COUNTRIES = frozenset({
    "uk", "united kingdom", "germany", "france", "netherlands", "sweden",
    "norway", "denmark", "finland", "poland", "spain", "italy", "switzerland",
    "austria", "belgium", "portugal", "ireland", "australia", "new zealand",
    "brazil", "mexico", "canada", "united states", "usa", "japan", "south korea",
})


def filter_by_location(jobs: list[Job]) -> list[Job]:
    """Drop jobs that are explicitly based in a non-India country with no remote signal."""
    eligible = []
    for job in jobs:
        loc = job.location.lower()
        if job.source == "HN Hiring":
            eligible.append(job)
            continue
        if any(sig in loc for sig in _REMOTE_SIGNALS):
            eligible.append(job)
            continue
        if any(country in loc for country in _EXCLUDE_COUNTRIES):
            continue  # drop it
        eligible.append(job)  # unknown location — let AI decide
    return eligible


def rank_jobs(
    resume_text: str,
    jobs: list[Job],
    n: int,
    client: Groq,
    location: str = "India",
) -> list[Job]:
    if not jobs:
        return []

    jobs = filter_by_location(jobs)
    if not jobs:
        return []

    # Take up to 8 jobs per source so all sources get fair representation
    from collections import defaultdict
    by_source: dict = defaultdict(list)
    for job in jobs:
        by_source[job.source].append(job)
    sampled: list[Job] = []
    for src_jobs in by_source.values():
        sampled.extend(src_jobs[:8])
    jobs = sampled
    n = min(n, len(jobs))

    job_summaries = []
    for i, job in enumerate(jobs):
        loc_note = f" | Salary: {job.salary}" if job.salary else ""
        job_summaries.append(
            f"[{i}] {job.company} — {job.title} ({job.source}) | {job.location}{loc_note}\n"
            f"{job.description[:200]}\n---"
        )

    city_selected = location.lower() not in ("india", "remote (india ok)")
    location_instruction = (
        f"The candidate specifically wants jobs IN {location}. "
        f"ALWAYS prefer jobs physically located in {location} over remote jobs. "
        f"Score any job in {location} at least 2 points higher than an equivalent remote role."
        if city_selected else
        "The candidate is open to remote jobs or any location in India."
    )

    text = _chat(
        client,
        f"""You are a career advisor finding jobs for a candidate based in {location}, India.

LOCATION RULE — {location_instruction}

ELIGIBILITY — only include jobs that meet AT LEAST ONE of:
  a) Physically located in {location} or anywhere in India
  b) Fully remote with no country restriction (worldwide / open to India)
  c) Location is unspecified or ambiguous

NEVER select a job requiring relocation to UK, US, Europe, or any non-India country.

Ranking criteria (in order of priority):
  1. {'Jobs in ' + location + ' (highest priority)' if city_selected else 'Strong skill match'}
  2. {'Strong skill match with the resume' if city_selected else 'Remote jobs open to India'}
  3. Reputable company (product company, MNC, funded startup)
  4. Salary competitiveness

CANDIDATE RESUME:
{resume_text}

JOBS:
{chr(10).join(job_summaries)}

Return ONLY a JSON array (no markdown) with up to {n} entries, best match first. No duplicates.
[
  {{"index": <original_index>, "score": <1-10>, "rationale": "<5 words max>"}},
  ...
]""",
        temperature=0.2,
        max_tokens=4096,
    )

    try:
        rankings = _parse_json(text)
        ranked = []
        seen_idx: set[int] = set()
        for r in rankings[:n]:
            idx = r.get("index", 0)
            if isinstance(idx, int) and 0 <= idx < len(jobs) and idx not in seen_idx:
                seen_idx.add(idx)
                job = jobs[idx]
                job.score = float(r.get("score", 0))
                job.rationale = r.get("rationale", "")
                ranked.append(job)
        return ranked
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        print(f"[Rank] parse failed: {e} | raw: {text[:300]}")
        return jobs[:n]


def find_jobs(
    resume_text: str, n: int, client: Groq, location: str = "India"
) -> list[Job]:
    profile = extract_profile(resume_text, client)

    slug = profile.get("slug", "python")
    keywords: list[str] = profile.get("keywords", ["software", "engineer"])
    keywords_str = " ".join(keywords[:4])

    all_jobs: list[Job] = []
    all_jobs.extend(fetch_remoteok_jobs(slug))
    all_jobs.extend(fetch_arbeitnow_jobs(keywords_str, location))
    all_jobs.extend(fetch_hn_jobs(keywords, location))
    all_jobs.extend(fetch_jobicy_jobs(keywords, location))
    all_jobs.extend(fetch_remotive_jobs(keywords, location))
    all_jobs.extend(fetch_adzuna_jobs(keywords, location))

    if not all_jobs:
        return []

    return rank_jobs(resume_text, all_jobs, n, client, location)
