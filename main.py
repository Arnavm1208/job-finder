import argparse
import os
import re
import sys
from pathlib import Path

import anthropic
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn
from rich.table import Table

from email_drafter import draft_email
from job_searcher import find_jobs
from resume_parser import parse_resume
from resume_tailor import tailor_resume

console = Console()


def sanitize(s: str) -> str:
    return re.sub(r"[^\w\-]", "_", s).strip("_")[:50]


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="AI-powered job finder, resume tailor, and cold email drafter",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --resume resume.pdf --jobs 5 --name "Jane Smith"
  python main.py --resume resume.docx --jobs 3 --name "John Doe"

Outputs saved to ./output/:
  resume_Company_Title.txt   — tailored resume for each job
  email_Company_Title.txt    — cold application email for each job
        """,
    )
    parser.add_argument(
        "--resume", required=True, help="Path to your resume (.pdf, .docx, or .txt)"
    )
    parser.add_argument(
        "--jobs", type=int, default=5, metavar="N", help="Number of jobs to find (default: 5)"
    )
    parser.add_argument("--name", required=True, help='Your full name, e.g. "Jane Smith"')
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        console.print(
            "[bold red]Error:[/bold red] ANTHROPIC_API_KEY environment variable is not set.\n"
            "Set it with: [cyan]$env:ANTHROPIC_API_KEY = 'sk-ant-...'[/cyan] (PowerShell) "
            "or [cyan]export ANTHROPIC_API_KEY=sk-ant-...[/cyan] (bash)"
        )
        sys.exit(1)

    if args.jobs < 1 or args.jobs > 20:
        console.print("[bold red]Error:[/bold red] --jobs must be between 1 and 20.")
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)
    output_dir = Path("./output")
    output_dir.mkdir(exist_ok=True)

    console.print(
        Panel(
            f"[bold cyan]Job Finder[/bold cyan]\n"
            f"Candidate: [bold]{args.name}[/bold]   "
            f"Resume: [cyan]{args.resume}[/cyan]   "
            f"Target jobs: [bold]{args.jobs}[/bold]",
            expand=False,
        )
    )

    # ── Step 1: Parse resume ─────────────────────────────────────────────────
    with console.status("[bold green]Parsing resume...[/bold green]"):
        try:
            resume_text = parse_resume(args.resume)
        except Exception as exc:
            console.print(f"[bold red]Resume parse error:[/bold red] {exc}")
            sys.exit(1)

    char_count = len(resume_text)
    console.print(f"[green]✓[/green] Resume parsed — {char_count:,} characters\n")

    # ── Step 2: Fetch and rank jobs ──────────────────────────────────────────
    console.print("[bold]Searching RemoteOK, Arbeitnow, and HN Hiring...[/bold]")

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task("Fetching and ranking jobs with Claude...", total=None)
        try:
            jobs = find_jobs(resume_text, args.jobs, client)
            progress.update(task, description="Done.")
        except Exception as exc:
            console.print(f"[bold red]Job search error:[/bold red] {exc}")
            sys.exit(1)

    if not jobs:
        console.print(
            "[yellow]No matching jobs found.[/yellow] "
            "Check your internet connection or try a different resume."
        )
        sys.exit(0)

    # ── Job results table ────────────────────────────────────────────────────
    table = Table(
        title=f"Top {len(jobs)} Matched Jobs",
        show_lines=True,
        header_style="bold magenta",
    )
    table.add_column("#", style="dim", width=3)
    table.add_column("Company", style="cyan", min_width=14)
    table.add_column("Title", style="bold white", min_width=20)
    table.add_column("Location", style="yellow", min_width=10)
    table.add_column("Source", style="magenta", width=10)
    table.add_column("Score", style="green", width=7, justify="center")
    table.add_column("Match rationale", style="dim", min_width=28)

    for i, job in enumerate(jobs, 1):
        table.add_row(
            str(i),
            job.company,
            job.title,
            job.location,
            job.source,
            f"{job.score:.0f}/10",
            job.rationale or "—",
        )

    console.print()
    console.print(table)
    console.print()

    # ── Step 3: Tailor resumes + draft emails ────────────────────────────────
    console.print(
        f"[bold]Tailoring resume and drafting email for each of {len(jobs)} jobs...[/bold]\n"
    )

    saved: list[str] = []
    errors: list[str] = []

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.completed]/[progress.total]"),
        console=console,
    ) as progress:
        task = progress.add_task("Processing...", total=len(jobs))

        for job in jobs:
            label = f"{job.company} — {job.title}"
            progress.update(task, description=f"{label[:45]}")

            c_slug = sanitize(job.company)
            t_slug = sanitize(job.title)

            # Tailor resume
            try:
                tailored = tailor_resume(resume_text, job, args.name, client)
                resume_path = output_dir / f"resume_{c_slug}_{t_slug}.txt"
                resume_path.write_text(tailored, encoding="utf-8")
                saved.append(resume_path.name)
            except Exception as exc:
                errors.append(f"resume for {label}: {exc}")

            # Draft email
            try:
                email = draft_email(resume_text, job, args.name, client)
                email_path = output_dir / f"email_{c_slug}_{t_slug}.txt"
                email_path.write_text(email, encoding="utf-8")
                saved.append(email_path.name)
            except Exception as exc:
                errors.append(f"email for {label}: {exc}")

            progress.advance(task)

    # ── Summary ──────────────────────────────────────────────────────────────
    console.print(
        f"\n[bold green]Done![/bold green] "
        f"Saved {len(saved)} file(s) to [cyan]{output_dir.resolve()}[/cyan]:"
    )
    for name in saved:
        console.print(f"  [dim]→[/dim] {name}")

    if errors:
        console.print(f"\n[yellow]Warnings ({len(errors)}):[/yellow]")
        for err in errors:
            console.print(f"  [yellow]⚠[/yellow]  {err}")

    console.print()


if __name__ == "__main__":
    main()
