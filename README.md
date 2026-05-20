# JobFinder

AI-powered job matching that parses your resume, searches across multiple job boards, tailors your resume, and drafts a cold email — all in one click.

![JobFinder UI](https://i.imgur.com/placeholder.png)

## Features

- **Resume parsing** — PDF, DOCX, and TXT support
- **Multi-source search** — RemoteOK, Arbeitnow, HN Hiring, Jobicy, Remotive, Adzuna (India)
- **AI ranking** — Groq (Llama 3.3) ranks jobs by skill match and location preference
- **Tailored resume** — rewrites your resume for each job without fabricating anything
- **Cold email draft** — personalized outreach email per job
- **Location-aware** — city-level filtering for Indian cities + remote
- **Daily quota tracker** — shows remaining Groq API searches

## Tech Stack

- **Backend**: FastAPI + Python
- **AI**: Groq API (llama-3.3-70b-versatile for search/ranking, llama-3.1-8b-instant for resume/email)
- **Frontend**: Vanilla JS + Tailwind CSS
- **Job sources**: RemoteOK, Arbeitnow, HN Algolia, Jobicy, Remotive, Adzuna India

## Setup

### 1. Clone and install

```bash
git clone https://github.com/YOUR_USERNAME/job-finder.git
cd job-finder
pip install -r requirements.txt
```

### 2. Configure environment

Copy `.env.example` to `.env` and fill in your API keys:

```bash
cp .env.example .env
```

```env
GROQ_API_KEY=your_groq_key        # console.groq.com
ADZUNA_APP_ID=your_adzuna_app_id  # developer.adzuna.com
ADZUNA_APP_KEY=your_adzuna_key
```

### 3. Run

```bash
uvicorn app:app --reload
```

Open [http://localhost:8000](http://localhost:8000)

## Usage

1. Upload your resume (PDF, DOCX, or TXT)
2. Enter your name and select a location
3. Adjust the job count slider (1–10)
4. Click **Find Jobs**
5. Download tailored resumes and copy email drafts per job

## API Keys

| Service | Free tier | Link |
|---------|-----------|------|
| Groq | 100k tokens/day | [console.groq.com](https://console.groq.com) |
| Adzuna | 250 calls/day | [developer.adzuna.com](https://developer.adzuna.com) |

## License

MIT
