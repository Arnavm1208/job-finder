from groq import Groq

from job_searcher import Job

_SEP = "===END_RESUME==="
_MODEL = "llama-3.1-8b-instant"


def tailor_resumes_batch(
    resume_text: str, jobs: list[Job], name: str, client: Groq, location: str = "India"
) -> list[str]:
    """Tailor the resume for all jobs in a single API call."""
    if not jobs:
        return []

    jobs_block = "\n\n".join(
        f"JOB {i + 1} — {job.company} | {job.title} | {job.location}\n"
        f"URL: {job.url}\n"
        f"{job.description[:1200]}"
        for i, job in enumerate(jobs)
    )

    completion = client.chat.completions.create(
        model=_MODEL,
        messages=[
            {
                "role": "user",
                "content": f"""You are an expert resume consultant tailoring resumes for the Indian job market.

STRICT RULES:
- NEVER add skills, experience, credentials, or projects the candidate doesn't have
- Only reorder, reframe, and emphasize existing content to match each job
- Mirror language and keywords from the job description
- Keep all dates, company names, and factual details exactly as written
- Output plain text only — no markdown

ORIGINAL RESUME — {name} (target market: {location}, India):
{resume_text}

Below are {len(jobs)} jobs. Write a tailored version of the above resume for each one.
After EACH tailored resume (including the last), output this separator on its own line:
{_SEP}

{jobs_block}""",
            }
        ],
        temperature=0.4,
        max_tokens=8192,
    )

    import _quota
    if completion.usage:
        _quota.record(completion.usage.total_tokens)
    response_text = completion.choices[0].message.content or ""
    parts = [p.strip() for p in response_text.split(_SEP) if p.strip()]

    while len(parts) < len(jobs):
        parts.append(f"[Could not tailor resume for {jobs[len(parts)].company}]")

    return parts[: len(jobs)]
