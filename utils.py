"""utils.py — shared helper functions."""

import re


def extract_code_block(content: str, language: str) -> str:
    """
    Pull the first fenced code block for *language* out of an LLM response.
    Falls back to stripping all ``` markers if no match is found.
    """
    # Try language-specific fence first
    match = re.search(rf"```{re.escape(language)}\s*(.*?)```", content, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()

    # Generic fence fallback
    match = re.search(r"```(?:\w+)?\s*(.*?)```", content, re.DOTALL)
    if match:
        return match.group(1).strip()

    return content.replace("```", "").strip()


def truncate(text: str, max_chars: int = 400) -> str:
    """Truncate a string to max_chars for error messages."""
    return text[:max_chars] + "..." if len(text) > max_chars else text
