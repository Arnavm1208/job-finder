import json
import re

from groq import Groq

from job_searcher import Job

_MODEL = "llama-3.1-8b-instant"


def _parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def draft_emails_batch(
    resume_text: str, jobs: list[Job], name: str, client: Groq, location: str = "India"
) -> list[str]:
    """Draft cold emails for all jobs in a single API call."""
    if not jobs:
        return []

    jobs_block = "\n\n".join(
        f"JOB {i + 1} — {job.company} | {job.title} | {job.location}\n"
        f"Salary: {job.salary or 'not listed'}\n"
        f"{job.description[:800]}"
        for i, job in enumerate(jobs)
    )

    completion = client.chat.completions.create(
        model=_MODEL,
        messages=[
            {
                "role": "user",
                "content": f"""You write cold job application emails for Indian job seekers.

RULES for every email:
- Under 200 words (body only)
- Lead with specific value the candidate brings — no generic openers
- Reference actual details from the job posting
- Never use: "I believe I would be a great fit", "passionate about", "dynamic team", "leverage my skills"
- Mention IST availability if role is remote/global
- End with a low-pressure call to action

CANDIDATE: {name} | Location: {location}, India
RESUME SUMMARY:
{resume_text[:2000]}

Write one cold email for each of the {len(jobs)} jobs below.
Return a JSON array with exactly {len(jobs)} objects — one per job in order:
[
  {{"subject": "...", "to": "<email from job description or '[hiring contact]'>", "body": "..."}},
  ...
]

JOBS:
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

    try:
        data = _parse_json(response_text)
        results = []
        for i, item in enumerate(data[: len(jobs)]):
            job = jobs[i]
            subject = item.get("subject", f"Re: {job.title} at {job.company}")
            to_addr = item.get("to", "[hiring contact]")
            body = item.get("body", "")
            results.append(f"To: {to_addr}\nSubject: {subject}\n\n{body}")

        while len(results) < len(jobs):
            results.append(f"[Could not draft email for {jobs[len(results)].company}]")

        return results

    except (json.JSONDecodeError, KeyError, TypeError):
        return [response_text] * len(jobs)
