import re
import fitz
from ai_client import complete
from json_util import parse_json

EXTRACT_SYSTEM = """You are a precise claim extractor. Your job is to find SPECIFIC, VERIFIABLE factual claims — statistics, percentages, dates, financial figures, named entity facts, or any quantitative assertion.

STRICT RULES:
- ONLY extract claims that contain specific numbers, dates, dollar amounts, percentages, or named facts that can be verified against real-world data
- NEVER extract section headings, titles, or general topic sentences like "The AI sector continues to grow"
- NEVER extract vague statements without specific figures
- Each claim must be a complete, standalone factual sentence
- If the document has numbered claims like "Claim 1:", "Claim 2:", extract EXACTLY those sentences

Return ONLY a JSON array of strings. No markdown, no backticks, no explanation.

Example of GOOD claims:
["OpenAI was founded in 2012.", "The global AI market was valued at $142 billion in 2023.", "Tesla delivered 1.8 million vehicles in 2023."]

Example of BAD claims to NEVER extract:
["Artificial Intelligence Industry", "The EV transition continues to accelerate.", "Social Media & Internet Usage"]"""


def _labeled_claims_from_text(text: str) -> list[str]:
    """Extract lines explicitly labeled as Claim 1:, Claim 2:, etc."""
    claims = []
    for line in text.splitlines():
        line = line.strip()
        match = re.match(r"^Claim\s*\d{1,2}\s*[:.)]\s*(.+)$", line, re.IGNORECASE)
        if match:
            claim = match.group(1).strip()
            if len(claim) > 15:
                claims.append(claim)
    return claims


def _numbered_claims_from_text(text: str) -> list[str]:
    """Fallback: extract generic numbered lines like '1. ...' or '1) ...'"""
    claims = []
    for line in text.splitlines():
        line = line.strip()
        match = re.match(r"^\d{1,2}[.)]\s+(.+)$", line)
        if match:
            claim = match.group(1).strip()
            if len(claim) > 15:
                claims.append(claim)
    return claims


def extract_claims(pdf_bytes: bytes) -> list[str]:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    full_text = ""
    for page in doc:
        full_text += page.get_text()
    doc.close()

    if not full_text.strip():
        return []

    # Priority 1: explicitly labeled "Claim N:" lines
    labeled = _labeled_claims_from_text(full_text)
    if len(labeled) >= 3:
        return labeled

    # Priority 2: generic numbered lines
    numbered = _numbered_claims_from_text(full_text)
    if len(numbered) >= 5:
        return numbered

    # Priority 3: Claude extraction
    try:
        raw = complete(
            EXTRACT_SYSTEM,
            f"Extract only specific, verifiable factual claims (with numbers, dates, or figures) from this document. Do NOT extract section headings or vague sentences:\n\n{full_text[:12000]}",
            max_tokens=1500,
        )
        claims = parse_json(raw)
        if not isinstance(claims, list):
            raise ValueError("Claim extractor did not return a JSON array")
        return [str(c) for c in claims if c]
    except Exception:
        if numbered:
            return numbered
        raise