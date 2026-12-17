"""Loading and validating config.yaml."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .money import to_cents

DEFAULT_WEIGHTS = {"savings_rate": 3.0, "needs_vs_wants": 2.5, "budget_adherence": 2.5, "trend": 2.0}


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    base_dir: Path
    currency: str = "EUR"
    categories: list[str] = field(default_factory=list)
    budgets: dict[str, int] = field(default_factory=dict)  # category -> cents per month
    needs: list[str] = field(default_factory=list)
    wants: list[str] = field(default_factory=list)
    keywords: dict[str, list[str]] = field(default_factory=dict)
    savings_target_rate_pct: float = 20.0
    savings_monthly_amount: int | None = None  # cents
    wants_target_pct: float = 30.0  # wants as % of net income
    score_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    bank_csv: dict[str, Any] = field(default_factory=dict)
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "medium"
    db_path: Path = Path("spendwise.db")
    inbox_dir: Path = Path("inbox")
    archive_dir: Path = Path("archive")

    @property
    def default_category(self) -> str:
        return "other" if "other" in self.categories else self.categories[-1]

    def kind_of(self, category: str) -> str:
        if category in self.needs:
            return "need"
        if category in self.wants:
            return "want"
        return "unclassified"

    def normalise_category(self, raw: str | None) -> str:
        """Map a free-text category (from Claude or the user) onto a configured one."""
        if not raw:
            return self.default_category
        key = raw.strip().lower().replace(" ", "_").replace("-", "_")
        if key in self.categories:
            return key
        guess = self.guess_category(raw)
        return guess or self.default_category

    def guess_category(self, text: str) -> str | None:
        """Keyword match a merchant/description against config keywords."""
        low = text.lower()
        for cat in self.categories:
            if cat.replace("_", " ") == low.strip() or cat == low.strip():
                return cat
        for cat, words in self.keywords.items():
            for w in words:
                if re.search(rf"(?<!\w){re.escape(w.lower())}(?!\w)", low):
                    return cat
        return None


def load_config(base_dir: Path | str = ".", path: Path | str | None = None) -> Config:
    base = Path(base_dir).resolve()
    cfg_path = Path(path) if path else base / "config.yaml"
    if not cfg_path.exists():
        raise ConfigError(f"config not found: {cfg_path} (copy config.example.yaml to config.yaml)")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    return parse_config(raw, base)


def parse_config(raw: dict[str, Any], base: Path) -> Config:
    cats = [str(c).strip().lower() for c in raw.get("categories") or []]
    if not cats:
        raise ConfigError("config: 'categories' must list at least one category")
    if len(set(cats)) != len(cats):
        raise ConfigError("config: duplicate category names")

    def check(names, where):
        unknown = [n for n in names if n not in cats]
        if unknown:
            raise ConfigError(f"config: {where} refers to unknown categories: {', '.join(unknown)}")

    budgets = {str(k).lower(): to_cents(v) for k, v in (raw.get("budgets") or {}).items()}
    check(budgets, "budgets")
    nw = raw.get("needs_wants") or {}
    needs = [str(c).lower() for c in nw.get("needs") or []]
    wants = [str(c).lower() for c in nw.get("wants") or []]
    check(needs + wants, "needs_wants")
    overlap = set(needs) & set(wants)
    if overlap:
        raise ConfigError(f"config: categories in both needs and wants: {', '.join(sorted(overlap))}")
    keywords = {str(k).lower(): [str(w) for w in v or []] for k, v in (raw.get("keywords") or {}).items()}
    check(keywords, "keywords")

    goal = raw.get("savings_goal") or {}
    weights = dict(DEFAULT_WEIGHTS)
    weights.update({k: float(v) for k, v in ((raw.get("score") or {}).get("weights") or {}).items()})
    unknown_w = set(weights) - set(DEFAULT_WEIGHTS)
    if unknown_w:
        raise ConfigError(f"config: unknown score weights: {', '.join(sorted(unknown_w))}")
    if abs(sum(weights.values()) - 10) > 1e-6:
        raise ConfigError("config: score weights must add up to 10")

    paths = raw.get("paths") or {}
    claude = raw.get("claude") or {}
    return Config(
        base_dir=base,
        currency=str(raw.get("currency", "EUR")).upper(),
        categories=cats,
        budgets=budgets,
        needs=needs,
        wants=wants,
        keywords=keywords,
        savings_target_rate_pct=float(goal.get("target_rate_pct", 20)),
        savings_monthly_amount=to_cents(goal["monthly_amount"]) if goal.get("monthly_amount") else None,
        wants_target_pct=float((raw.get("score") or {}).get("wants_target_pct", 30)),
        score_weights=weights,
        bank_csv=dict(raw.get("bank_csv") or {}),
        claude_model=str(claude.get("model", "claude-opus-5-5")),
        claude_effort=str(claude.get("effort", "medium")),
        db_path=base / paths.get("db", "spendwise.db"),
        inbox_dir=base / paths.get("inbox", "inbox"),
        archive_dir=base / paths.get("archive", "archive"),
    )
