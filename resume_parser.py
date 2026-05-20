import pdfplumber
from docx import Document
from pathlib import Path


def parse_resume(path: str) -> str:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Resume not found: {path}")

    suffix = p.suffix.lower()

    if suffix == ".pdf":
        pages = []
        with pdfplumber.open(str(p)) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text and text.strip():
                    pages.append(text.strip())
        if not pages:
            raise ValueError("PDF appears to be scanned/image-only — no text could be extracted.")
        return "\n\n".join(pages)

    elif suffix == ".docx":
        doc = Document(str(p))
        lines = [para.text for para in doc.paragraphs if para.text.strip()]
        if not lines:
            raise ValueError("DOCX file contains no readable text.")
        return "\n".join(lines)

    elif suffix == ".txt":
        text = p.read_text(encoding="utf-8")
        if not text.strip():
            raise ValueError("TXT file is empty.")
        return text

    else:
        raise ValueError(
            f"Unsupported format '{suffix}'. Provide a .pdf, .docx, or .txt file."
        )
