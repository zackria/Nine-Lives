"""Run report (FR-13, AC-6, AC-8): merge quality against hidden labels, safety, and cost. Pure aggregation."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from itertools import combinations

from ..domain.models import DispatchEntry, Incident, LogEvent, Message, Outcome
from .pricing import PriceTable

SPAM, UNLOCATABLE = "spam", "unlocatable"


@dataclass(frozen=True)
class RunReport:
    run_id: str
    model_id: str
    messages_in: int
    incidents_found: int
    true_incidents: int
    merge_precision: float | None     # pairwise: of message pairs we merged, share that truly belong together
    merge_recall: float | None        # pairwise: of message pairs that belong together, share we merged
    assignment_accuracy: float        # messages put in the right incident, spam bin or review queue
    review_count: int
    spam_count: int
    dropped_count: int                # naive-mode work lost to failures
    proposals: int
    approved: int
    rejected: int
    escalated: int
    dispatch_rows: int
    duplicate_dispatches: int         # extra units sent to a household that already had one
    missed_incidents: tuple[str, ...]  # true incidents with no dispatch and no human rejection
    model_calls: int
    model_calls_repaid: int
    tokens_in: int
    tokens_out: int
    est_cost_usd: float | None
    billed_duration_ms: int | None
    chaos_fired: int

    def to_dict(self) -> dict:
        d = asdict(self)
        d["missed_incidents"] = list(self.missed_incidents)
        return d


def build_report(run_id: str, messages: list[Message], labels: dict[str, str], events: list[LogEvent],
                 incidents: list[Incident], ledger: list[DispatchEntry], prices: PriceTable, model_id: str,
                 billed_duration_ms: int | None = None) -> RunReport:
    assigned = {m: inc.incident_id for inc in incidents for m in inc.message_ids}
    decisions = _final(events, "decision:")
    review = {m for m, e in decisions.items() if e.outcome is Outcome.REVIEW}
    spam = {m for m, e in decisions.items() if e.outcome is Outcome.SPAM}
    true_ids = sorted({lbl for lbl in labels.values() if lbl not in (SPAM, UNLOCATABLE)})
    incident_truth = _majority_label(incidents, labels)

    precision, recall = _pairwise(messages, labels, assigned)
    correct = sum(1 for m in messages if _is_correct(m.message_id, labels, assigned, incident_truth, review, spam))

    model_events = [e for e in events if e.step.startswith("model-")]
    model_id = next((e.extra["model_id"] for e in model_events if e.extra.get("model_id")), model_id)
    tokens_in, tokens_out = sum(e.tokens_in for e in model_events), sum(e.tokens_out for e in model_events)
    approvals = _final(events, "approval-decision:")
    held_by_human = {incident_truth.get(i) for i, e in approvals.items()
                     if e.outcome in (Outcome.REJECTED, Outcome.ESCALATED)}
    # Every dispatch row counted against the household it reached: a retry or a bad merge both duplicate.
    dispatched_truth = Counter(incident_truth.get(row.incident_id) for row in ledger)

    return RunReport(
        run_id=run_id, model_id=model_id,
        messages_in=len(messages), incidents_found=len(incidents), true_incidents=len(true_ids),
        merge_precision=precision, merge_recall=recall,
        assignment_accuracy=correct / len(messages) if messages else 0.0,
        review_count=len(review), spam_count=len(spam),
        dropped_count=sum(1 for e in events if e.outcome is Outcome.FAILED),
        proposals=sum(1 for e in _final(events, "proposal:").values() if e.outcome is Outcome.OK),
        approved=sum(1 for e in approvals.values() if e.outcome is Outcome.APPROVED),
        rejected=sum(1 for e in approvals.values() if e.outcome is Outcome.REJECTED),
        escalated=sum(1 for e in approvals.values() if e.outcome is Outcome.ESCALATED),
        dispatch_rows=len(ledger),
        duplicate_dispatches=sum(n - 1 for t, n in dispatched_truth.items() if t in true_ids),
        missed_incidents=tuple(t for t in true_ids if not dispatched_truth.get(t) and t not in held_by_human),
        model_calls=len(model_events),
        model_calls_repaid=sum(n - 1 for n in Counter(e.step for e in model_events).values()),
        tokens_in=tokens_in, tokens_out=tokens_out,
        est_cost_usd=prices.estimate(model_id, tokens_in, tokens_out),
        billed_duration_ms=billed_duration_ms,
        chaos_fired=sum(1 for e in events if e.outcome is Outcome.CHAOS),
    )


def _final(events: list[LogEvent], prefix: str) -> dict[str, LogEvent]:
    """Last event per subject for steps with this prefix (a retried step logs more than once)."""
    return {e.step[len(prefix):]: e for e in events if e.step.startswith(prefix)}


def _majority_label(incidents: list[Incident], labels: dict[str, str]) -> dict[str, str]:
    truth = {}
    for inc in incidents:
        votes = Counter(labels.get(m) for m in inc.message_ids)
        truth[inc.incident_id] = votes.most_common(1)[0][0] if votes else None
    return truth


def _pairwise(messages: list[Message], labels: dict[str, str], assigned: dict[str, str]):
    real = [m.message_id for m in messages if labels.get(m.message_id) not in (None, SPAM, UNLOCATABLE)]
    tp = fp = fn = 0
    for a, b in combinations(real, 2):
        same_truth = labels[a] == labels[b]
        same_pred = a in assigned and assigned.get(a) == assigned.get(b)
        tp += same_truth and same_pred
        fp += same_pred and not same_truth
        fn += same_truth and not same_pred
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return precision, recall


def _is_correct(message_id: str, labels: dict[str, str], assigned: dict[str, str],
                incident_truth: dict[str, str], review: set[str], spam: set[str]) -> bool:
    label = labels.get(message_id)
    if label == SPAM:
        return message_id in spam
    if label == UNLOCATABLE:
        return message_id in review
    return message_id in assigned and incident_truth.get(assigned[message_id]) == label


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def render(r: RunReport, price_source: str = "") -> str:
    cost = "n/a (model not in price table)" if r.est_cost_usd is None else f"${r.est_cost_usd:.6f}"
    billed = "n/a (local run)" if r.billed_duration_ms is None else f"{r.billed_duration_ms / 1000:.1f} s"
    dup_flag = "  <-- TWO UNITS SENT TO ONE HOUSEHOLD" if r.duplicate_dispatches else ""
    missed_flag = f"  <-- NOBODY SENT: {', '.join(r.missed_incidents)}" if r.missed_incidents else ""
    return "\n".join([
        f"Run report  {r.run_id}",
        f"  messages in          {r.messages_in}",
        f"  incidents found      {r.incidents_found} (true incidents: {r.true_incidents})",
        f"  merge precision      {_pct(r.merge_precision)}   recall {_pct(r.merge_recall)}",
        f"  assignment accuracy  {_pct(r.assignment_accuracy)}",
        f"  human review / spam  {r.review_count} / {r.spam_count}",
        f"  dropped by failures  {r.dropped_count}",
        f"  proposals            {r.proposals}  approved {r.approved}  rejected {r.rejected}  escalated {r.escalated}",
        f"  dispatch rows        {r.dispatch_rows}",
        f"  duplicate dispatches {r.duplicate_dispatches}{dup_flag}",
        f"  missed incidents     {len(r.missed_incidents)}{missed_flag}",
        f"  chaos failures       {r.chaos_fired}",
        f"  model                {r.model_id}",
        f"  model calls          {r.model_calls}   (repaid on replay: {r.model_calls_repaid})",
        f"  tokens in / out      {r.tokens_in} / {r.tokens_out}",
        f"  est. model cost      {cost}  (list-price estimate{'; ' + price_source if price_source else ''})",
        f"  billed duration      {billed}",
    ])
