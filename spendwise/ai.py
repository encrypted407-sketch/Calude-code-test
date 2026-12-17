"""Claude API calls: receipt extraction (vision) and the score summary.

Everything goes through `ClaudeClient`, so the rest of the app (and the tests)
can swap in a fake. Errors that mean "try again later" - no network, no
credentials, rate limits, server errors - are raised as `ClaudeUnavailable` so
callers can queue the work instead of failing.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import anthropic
from pydantic import BaseModel, Field

from .config import Config

IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
               ".gif": "image/gif", ".webp": "image/webp"}
RECEIPT_SUFFIXES = set(IMAGE_TYPES) | {".pdf"}

# Server-side refusal fallback: if the main model declines, the API retries on a
# suitable fallback model inside the same call.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeUnavailable(RuntimeError):
    """Transient: queue the work and retry on the next run."""


class ClaudeFailed(RuntimeError):
    """Permanent for this input (bad request, refusal, unreadable receipt)."""


class ReceiptItem(BaseModel):
    name: str
    amount: float = Field(description="Line total in the receipt currency")


class ReceiptData(BaseModel):
    is_receipt: bool = Field(description="False if the image/document is not a purchase receipt")
    merchant: str
    date: str = Field(description="Purchase date as YYYY-MM-DD, or empty string if not visible")
    total: float = Field(description="Final amount paid, including tax/tips, after discounts")
    currency: str = Field(description="ISO 4217 code, e.g. EUR")
    category: str = Field(description="Exactly one of the allowed category names")
    items: list[ReceiptItem]


class ScoreSummary(BaseModel):
    summary: str = Field(description="2-3 sentence plain-English summary of the month")
    suggestions: list[str] = Field(description="2 or 3 specific, actionable suggestions")


def _receipt_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}}
    if suffix in IMAGE_TYPES:
        return {"type": "image", "source": {"type": "base64", "media_type": IMAGE_TYPES[suffix], "data": data}}
    raise ClaudeFailed(f"unsupported receipt file type: {suffix}")


class ClaudeClient:
    def __init__(self, cfg: Config, client: anthropic.Anthropic | None = None):
        self.cfg = cfg
        self._client = client

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or an `ant auth login` profile
        return self._client

    def _parse(self, *, system: str, content: list[dict], schema: type[BaseModel]) -> BaseModel:
        try:
            response = self.client.beta.messages.parse(
                model=self.cfg.claude_model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_format=schema,
                output_config={"effort": self.cfg.claude_effort},
                betas=[_FALLBACK_BETA],
                fallbacks="default",
            )
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as exc:
            raise ClaudeUnavailable(f"Claude API unreachable: {exc}") from exc
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise ClaudeUnavailable(f"Claude API credentials rejected: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500 or exc.status_code == 529:
                raise ClaudeUnavailable(f"Claude API error {exc.status_code}") from exc
            raise ClaudeFailed(f"Claude API error {exc.status_code}: {exc.message}") from exc
        except TypeError as exc:  # raised by the SDK when no credentials can be resolved
            if "authentication" in str(exc).lower():
                raise ClaudeUnavailable("no Claude API credentials (run `ant auth login` or set ANTHROPIC_API_KEY)") from exc
            raise
        if response.stop_reason == "refusal":
            raise ClaudeFailed("Claude declined to process this request")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise ClaudeFailed(f"no structured output returned (stop_reason={response.stop_reason})")
        return response.parsed_output

    def extract_receipt(self, path: Path) -> ReceiptData:
        cats = ", ".join(self.cfg.categories)
        system = (
            "You extract structured data from photos and scans of purchase receipts for a personal "
            "expense tracker in Ireland. Read the receipt carefully. Use the final total actually paid. "
            "Dates on Irish receipts are day-first (DD/MM/YYYY). If a field is not visible, use an empty "
            "string (or 0 for numbers) rather than guessing. "
            f"Choose `category` from exactly this list: {cats}. Pick the category that best describes the "
            "purchase as a whole (e.g. a supermarket shop is groceries even if it includes a snack)."
        )
        content = [_receipt_block(path), {"type": "text", "text": "Extract this receipt."}]
        result = self._parse(system=system, content=content, schema=ReceiptData)
        assert isinstance(result, ReceiptData)
        return result

    def summarise_score(self, breakdown: dict) -> ScoreSummary:
        system = (
            "You are a calm, non-judgemental personal-finance coach. You are given a rules-based "
            "money-mindfulness score for one month (amounts in EUR). Write a short summary grounded only "
            "in the numbers provided, then 2-3 concrete suggestions for next month that target the "
            "lowest-scoring parts. Use euro amounts where helpful. No generic advice, no disclaimers."
        )
        content = [{"type": "text", "text": json.dumps(breakdown, indent=2)}]
        result = self._parse(system=system, content=content, schema=ScoreSummary)
        assert isinstance(result, ScoreSummary)
        return result
