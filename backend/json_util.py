import json
import re


def parse_json(text: str):
    cleaned = re.sub(r"```(?:json)?", "", text).strip().rstrip("`").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    for pattern in (r"\[.*\]", r"\{.*\}"):
        match = re.search(pattern, cleaned, re.DOTALL)
        if match:
            return json.loads(match.group())

    raise ValueError(f"Could not parse JSON from model output: {cleaned[:200]}...")
