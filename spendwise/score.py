"""Money-mindfulness score out of 10: transparent, rules-based, each part explained."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .config import Config
from .money import fmt
from .report import MonthSummary


@dataclass
class ScorePart:
    name: str
    points: float
    max_points: float
    detail: str


@dataclass
class Score:
    month: str
    parts: list[ScorePart]

    @property
    def total(self) -> float:
        return round(sum(p.points for p in self.parts), 1)

    def to_dict(self, summary: MonthSummary) -> dict:
        return {
            "month": self.month,
            "total_score": self.total,
            "out_of": 10,
            "parts": [asdict(p) for p in self.parts],
            "figures_eur": {
                "net_income": summary.net / 100,
                "spending": summary.spend / 100,
                "saved": summary.savings / 100,
                "needs": summary.needs / 100,
                "wants": summary.wants / 100,
                "categories": [
                    {"category": c.category, "type": c.kind, "spent": c.spent / 100,
                     "budget": c.budget / 100 if c.budget else None}
                    for c in summary.categories
                ],
            },
        }


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def savings_part(s: MonthSummary, cfg: Config, w: float) -> ScorePart:
    target = cfg.savings_target_rate_pct / 100
    if s.savings_rate is None:
        return ScorePart("Savings rate", 0.0, w, "no net income recorded this month, so savings can't be measured")
    rate = s.savings_rate
    frac = _clamp(rate / target) if target > 0 else (1.0 if rate >= 0 else 0.0)
    return ScorePart("Savings rate", round(w * frac, 2), w,
                     f"saved {fmt(s.savings, cfg.currency)} = {100 * rate:.1f}% of net pay "
                     f"(target {cfg.savings_target_rate_pct:g}%; full points at target, scaled below)")


def needs_wants_part(s: MonthSummary, cfg: Config, w: float) -> ScorePart:
    target = cfg.wants_target_pct / 100
    if s.spend == 0:
        return ScorePart("Needs vs wants", round(w / 2, 2), w, "no spending recorded; neutral half points")
    if s.net > 0:
        share, basis = s.wants / s.net, "of net pay"
    else:
        share, basis = s.wants / s.spend, "of spending (no income recorded)"
    # Full points at or under target; zero at double the target.
    frac = 1.0 if share <= target else _clamp(1 - (share - target) / target)
    return ScorePart("Needs vs wants", round(w * frac, 2), w,
                     f"wants {fmt(s.wants, cfg.currency)} = {100 * share:.1f}% {basis}, needs "
                     f"{fmt(s.needs, cfg.currency)} (full points at <= {cfg.wants_target_pct:g}%, "
                     f"zero at {2 * cfg.wants_target_pct:g}%)")


def budget_part(s: MonthSummary, cfg: Config, w: float) -> ScorePart:
    lines = [c for c in s.categories if c.budget]
    if not lines:
        return ScorePart("Budget adherence", round(w / 2, 2), w, "no budgets configured; neutral half points")
    # Each budgeted category scores min(1, budget / spent); 1.0 when on or under budget.
    fracs = [1.0 if c.spent <= c.budget else c.budget / c.spent for c in lines]
    over = [c for c in lines if c.spent > c.budget]
    detail = f"{len(lines) - len(over)}/{len(lines)} budgeted categories within budget"
    if over:
        detail += "; over: " + ", ".join(
            f"{c.category} by {fmt(c.spent - c.budget, cfg.currency)}" for c in over)
    return ScorePart("Budget adherence", round(w * sum(fracs) / len(fracs), 2), w, detail)


def trend_part(s: MonthSummary, prev: MonthSummary | None, cfg: Config, w: float) -> ScorePart:
    if prev is None or prev.spend == 0:
        return ScorePart("Month-on-month trend", round(w / 2, 2), w,
                         "no spending recorded last month to compare against; neutral half points")
    change = (s.spend - prev.spend) / prev.spend
    # Full points if spending fell or stayed flat; zero at a 20% increase.
    frac = 1.0 if change <= 0 else _clamp(1 - change / 0.20)
    direction = "down" if change < 0 else "up" if change > 0 else "flat"
    return ScorePart("Month-on-month trend", round(w * frac, 2), w,
                     f"spending {direction} {abs(100 * change):.1f}% vs {prev.month} "
                     f"({fmt(prev.spend, cfg.currency)} -> {fmt(s.spend, cfg.currency)}; "
                     f"full points if flat or down, zero at +20%)")


def compute_score(s: MonthSummary, prev: MonthSummary | None, cfg: Config) -> Score:
    w = cfg.score_weights
    return Score(s.month, [
        savings_part(s, cfg, w["savings_rate"]),
        needs_wants_part(s, cfg, w["needs_vs_wants"]),
        budget_part(s, cfg, w["budget_adherence"]),
        trend_part(s, prev, cfg, w["trend"]),
    ])


def render_score(score: Score) -> str:
    out = [f"Money-mindfulness score - {score.month}: {score.total:.1f} / 10", ""]
    for p in score.parts:
        out.append(f"  {p.name:<22}{p.points:>5.1f} / {p.max_points:g}")
        out.append(f"      {p.detail}")
    return "\n".join(out)
