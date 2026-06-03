import os
import time
from ai_client import complete_for_verify
from json_util import parse_json
from tavily import TavilyClient

tavily_client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))

VERIFY_DELAY_SEC = float(os.getenv("VERIFY_DELAY_SEC", "1.5"))
TAVILY_DEPTH = os.getenv("TAVILY_SEARCH_DEPTH", "advanced")
TAVILY_MAX_RESULTS = int(os.getenv("TAVILY_MAX_RESULTS", "5"))

VERDICT_SYSTEM = """You are a strict, unforgiving fact-checker. You are given a claim and live web search evidence. Determine the verdict based ONLY on whether the claim's specific details are correct.

VERDICT RULES — follow exactly:
- "Verified": Every specific detail in the claim (numbers, dates, names, figures) matches the evidence exactly or within a 5% margin.
- "Inaccurate": The claim is about a real thing BUT contains a wrong number, wrong date, wrong figure, or outdated stat. The topic exists but the specific detail is provably wrong.
- "False": The claim is completely fabricated, the event never happened, or evidence directly contradicts the core assertion entirely.

CRITICAL EXAMPLES:
- Claim says "$150 billion", evidence says "$356 billion" → "Inaccurate"
- Claim says "founded in 2012", evidence says "founded in 2015" → "Inaccurate"
- Claim says "banned permanently", evidence says "temporarily banned then lifted" → "False"
- Claim says "10 billion population in 2023", evidence says "8 billion" → "False"
- Claim says "$68.7 billion", evidence says "$69 billion" → "Verified" (within margin)

DO NOT mark a claim Verified just because the topic exists. The SPECIFIC FIGURES must match.

Respond ONLY with a valid JSON object. No markdown, no backticks:
{
  "verdict": "Verified" or "Inaccurate" or "False",
  "explanation": "One sentence. If wrong, state the exact correct figure from the evidence.",
  "correct_fact": "The actual correct figure or fact if Inaccurate or False, otherwise empty string.",
  "source_url": "Most relevant source URL from evidence, or empty string.",
  "confidence": "High" or "Medium" or "Low"
}"""


def _complete_with_retry(system: str, user: str, max_tokens: int, retries: int = 4) -> str:
    """Call verify LLM with exponential backoff on 429 rate limit errors."""
    delay = 5
    for attempt in range(retries):
        try:
            return complete_for_verify(system, user, max_tokens=max_tokens)
        except Exception as e:
            msg = str(e)
            if "429" in msg or "rate limit" in msg.lower():
                if attempt < retries - 1:
                    time.sleep(delay)
                    delay *= 2  # 5s → 10s → 20s → 40s
                    continue
            raise
    raise RuntimeError("Verify LLM rate limit: max retries exceeded")


def search_claim_evidence(claim: str) -> tuple[str, str]:
    """Step 1: web search. Returns (context, top_source_url)."""
    search_results = tavily_client.search(
        query=claim,
        search_depth=TAVILY_DEPTH,
        max_results=TAVILY_MAX_RESULTS,
        include_answer=True,
    )

    context_parts = []
    top_url = ""
    if search_results.get("answer"):
        context_parts.append(f"Web Summary: {search_results['answer']}")

    for i, result in enumerate(search_results.get("results", [])[:3]):
        context_parts.append(
            f"Source {i+1}: {result.get('title', '')}\n"
            f"URL: {result.get('url', '')}\n"
            f"Content: {result.get('content', '')[:400]}"
        )
        if i == 0:
            top_url = result.get("url", "")

    return "\n\n".join(context_parts), top_url


def judge_claim_with_evidence(claim: str, context: str, top_url: str = "") -> dict:
    """Step 2: AI verdict from web evidence."""
    raw = _complete_with_retry(
        VERDICT_SYSTEM,
        f"Claim: {claim}\n\nSearch Evidence:\n{context}",
        max_tokens=400,
    )
    result = parse_json(raw)
    result["claim"] = claim
    if not result.get("source_url"):
        result["source_url"] = top_url
    return result


def verify_claim(claim: str, on_phase=None) -> dict:
    """One claim: web search → AI verify → result dict."""
    if on_phase:
        on_phase("searching")

    try:
        context, top_url = search_claim_evidence(claim)
    except Exception as e:
        error_msg = str(e)
        print(f"[TAVILY ERROR] Claim '{claim[:50]}...' - {error_msg}")
        return {
            "claim": claim,
            "verdict": "False",
            "explanation": f"Search failed: {error_msg[:100]}",
            "correct_fact": "",
            "source_url": "",
            "confidence": "Low",
        }

    if on_phase:
        on_phase("verifying")

    try:
        return judge_claim_with_evidence(claim, context, top_url)
    except Exception as e:
        return {
            "claim": claim,
            "verdict": "False",
            "explanation": f"Verdict generation failed: {str(e)[:120]}",
            "correct_fact": "",
            "source_url": top_url,
            "confidence": "Low",
        }


def process_claims_flow(
    claims: list[str],
    *,
    on_step=None,
    on_result=None,
) -> list[dict]:
    """
    User flow (strictly sequential):
      Claim 1 → Web search → AI verify → Result
      → Claim 2 → Web search → AI verify → Result → …
    """
    cleaned = [c.strip() for c in claims if c and c.strip()]
    results: list[dict] = []

    for i, claim in enumerate(cleaned):
        if i > 0:
            time.sleep(VERIFY_DELAY_SEC)

        claim_num = i + 1

        if on_step:
            on_step("claim", claim_num, claim)

        def _phase(phase: str) -> None:
            if on_step:
                on_step(phase, claim_num, claim)

        result = verify_claim(claim, on_phase=_phase)
        results.append(result)

        if on_step:
            on_step("result", claim_num, result)
        if on_result:
            on_result(result, claim_num)

    return results


def verify_claims(claims: list[str], on_phase=None) -> list[dict]:
    if on_phase:
        return process_claims_flow(
            claims,
            on_step=lambda phase, _num, _data: on_phase(phase),
        )
    return process_claims_flow(claims)