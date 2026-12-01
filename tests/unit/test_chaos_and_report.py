"""Seeded chaos plan and the run report's quality, safety and cost metrics."""
import pytest

from nine_lives.application.pricing import Price, PriceTable
from nine_lives.application.report import build_report, render
from nine_lives.domain.errors import InjectedFailure
from nine_lives.domain.models import DispatchEntry, Incident, LogEvent, Message, Outcome
from nine_lives.infrastructure.chaos.seeded_chaos_policy import ChaosPlan, NoChaos, SeededChaosPolicy
from nine_lives.infrastructure.in_memory import InMemoryRunLog


# ------------------------------------------------------------------ chaos (FR-11)
def test_plan_has_nine_points_across_every_step_kind():
    points = ChaosPlan.build(9).points
    assert len(points) == len(set(points)) == 9
    kinds = {p.split("#")[0] for p in points}
    assert {"model", "geocode", "merge", "dispatch"} <= kinds
    assert kinds & {"approval-submit", "approval-resume"}


def test_plan_is_reproducible_and_seed_sensitive():
    first, second = ChaosPlan.build(9), ChaosPlan.build(9)
    assert first.points == second.points
    assert any(ChaosPlan.build(s).points != first.points for s in range(20))


def test_policy_fires_each_point_once_and_no_chaos_never_fires():
    log = InMemoryRunLog()
    policy = SeededChaosPolicy(ChaosPlan(("dispatch#1",)), log, "r")
    with pytest.raises(InjectedFailure):
        policy.maybe_fail("dispatch#1")
    policy.maybe_fail("dispatch#1")
    policy.maybe_fail("dispatch#2")
    NoChaos().maybe_fail("dispatch#1")
    assert [e.outcome for e in log.events("r")] == [Outcome.CHAOS]


# ------------------------------------------------------------------ report (FR-13)
MESSAGES = [Message(m, "t", "s", "p") for m in ("A1", "A2", "B1", "C1", "S1", "U1")]
LABELS = {"A1": "I01", "A2": "I01", "B1": "I02", "C1": "I03", "S1": "spam", "U1": "unlocatable"}


def inc(iid, *msgs):
    return Incident(iid, "r", "P", iid, 0.0, 0.0, msgs, 1, (), (), "low", 0.9)


def ev(step, outcome, subject="", **kw):
    return LogEvent("r", step, outcome, subject=subject, **kw)


def test_report_scores_merges_duplicates_and_missed():
    incidents = [inc("INC-A1", "A1", "A2"), inc("INC-B1", "B1"), inc("INC-C1", "C1")]
    ledger = [DispatchEntry("k1", "r", "INC-A1", "U", "h", 1, "1"), DispatchEntry("k2", "r", "INC-A1", "U", "h", 2, "2"),
              DispatchEntry("k3", "r", "INC-B1", "U", "h", 1, "3")]
    events = [
        ev("decision:S1", Outcome.SPAM, "S1"), ev("decision:U1", Outcome.REVIEW, "U1"),
        ev("proposal:INC-A1", Outcome.OK, "INC-A1"), ev("proposal:INC-B1", Outcome.OK, "INC-B1"),
        ev("proposal:INC-C1", Outcome.OK, "INC-C1"),
        ev("approval-decision:INC-A1", Outcome.APPROVED, "INC-A1"),
        ev("approval-decision:INC-B1", Outcome.APPROVED, "INC-B1"),
        ev("approval-decision:INC-C1", Outcome.APPROVED, "INC-C1"),
        ev("model-A1-1", Outcome.OK, tokens_in=1000, tokens_out=100, extra={"model_id": "m"}),
        ev("model-A1-1", Outcome.OK, tokens_in=1000, tokens_out=100),
        ev("failure:triage:X", Outcome.FAILED), ev("chaos:dispatch#1", Outcome.CHAOS),
    ]
    r = build_report("r", MESSAGES, LABELS, events, incidents, ledger, PriceTable({"m": Price(1.0, 5.0)}), "other")
    assert (r.messages_in, r.incidents_found, r.true_incidents) == (6, 3, 3)
    assert (r.merge_precision, r.merge_recall, r.assignment_accuracy) == (1.0, 1.0, 1.0)
    assert (r.review_count, r.spam_count, r.dropped_count, r.chaos_fired) == (1, 1, 1, 1)
    assert (r.proposals, r.approved, r.rejected, r.escalated) == (3, 3, 0, 0)
    assert (r.dispatch_rows, r.duplicate_dispatches) == (3, 1)
    assert r.missed_incidents == ("I03",)
    assert (r.model_id, r.model_calls, r.model_calls_repaid) == ("m", 2, 1)
    assert r.est_cost_usd == pytest.approx(2000 / 1e6 + 200 / 1e6 * 5)
    assert r.to_dict()["missed_incidents"] == ["I03"]


def test_report_counts_bad_merges_rejections_and_split_households():
    # B1 wrongly merged into A's incident; A2 split into its own incident; C rejected by the coordinator.
    incidents = [inc("INC-A1", "A1", "B1"), inc("INC-A2", "A2"), inc("INC-C1", "C1")]
    ledger = [DispatchEntry("k1", "r", "INC-A1", "U", "h", 1, "1"), DispatchEntry("k2", "r", "INC-A2", "U", "h", 1, "2")]
    events = [ev("approval-decision:INC-C1", Outcome.REJECTED, "INC-C1"),
              ev("approval-decision:INC-A1", Outcome.APPROVED, "INC-A1")]
    r = build_report("r", MESSAGES, LABELS, events, incidents, ledger, PriceTable({}), "m")
    assert r.merge_precision == 0.0           # the only merged pair (A1, B1) is wrong
    assert r.merge_recall == 0.0              # the true pair (A1, A2) was split
    assert r.duplicate_dispatches == 1        # household I01 got two units: one per split incident
    assert "I03" not in r.missed_incidents    # a human rejected it: not missed
    assert r.rejected == 1


def test_report_with_no_pairs_and_no_messages():
    r = build_report("r", [], {}, [], [], [], PriceTable({}), "m")
    assert (r.merge_precision, r.merge_recall, r.assignment_accuracy) == (None, None, 0.0)


def test_render_flags_duplicates_missed_and_shows_billing():
    clean = build_report("r", MESSAGES, LABELS, [], [], [], PriceTable({"m": Price(1, 1)}), "m", billed_duration_ms=4200)
    text = render(clean, "list prices")
    assert "billed duration      4.2 s" in text
    assert "list-price estimate; list prices" in text
    ledger = [DispatchEntry("k1", "r", "INC-B1", "U", "h", 1, "1"), DispatchEntry("k2", "r", "INC-B1", "U", "h", 2, "2")]
    bad = build_report("r", MESSAGES, LABELS, [], [inc("INC-B1", "B1")], ledger, PriceTable({}), "m")
    text = render(bad)
    assert "TWO UNITS SENT TO ONE HOUSEHOLD" in text
    assert "NOBODY SENT: I01, I03" in text
    assert "n/a (model not in price table)" in text
    assert "n/a (local run)" in text
