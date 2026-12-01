"""End to end on the SDK's local durable runner: real checkpoints, replay, retries and callbacks."""
import time
import uuid

import pytest

from nine_lives.domain.models import Mode, Outcome, RunConfig
from nine_lives.gateway.base import TERMINAL
from nine_lives.gateway.local import LocalGateway


@pytest.fixture(scope="module")
def gw():
    g = LocalGateway()
    yield g
    g.close()


def run(gw, mode=Mode.PROTECTED, seed=9, chaos=True, decide=lambda p: True, timeout_s=3600):
    """Start a run and answer approvals with decide(p) -> True/False, or None to leave them waiting."""
    rid = f"t-{mode.value}-{seed}-{uuid.uuid4().hex[:6]}"
    gw.start(RunConfig(run_id=rid, mode=mode, seed=seed, chaos=chaos, approval_timeout_seconds=timeout_s))
    answered, deadline = set(), time.time() + 120
    while gw.status(rid) not in TERMINAL and time.time() < deadline:
        for p in gw.pending_approvals(rid):
            if p.callback_id not in answered and decide(p) is not None:
                gw.approve(p.callback_id, decide(p), approver="test")
                answered.add(p.callback_id)
        time.sleep(0.05)
    return rid, gw.status(rid), gw.report(rid)


def test_ac1_naive_duplicates_and_misses(gw):
    _, status, r = run(gw, Mode.NAIVE)
    assert status == "SUCCEEDED"
    assert r.duplicate_dispatches >= 1
    assert len(r.missed_incidents) >= 1


def test_ac2_protected_one_dispatch_per_true_incident(gw):
    rid, status, r = run(gw, Mode.PROTECTED)
    assert status == "SUCCEEDED"
    assert r.chaos_fired == 9
    assert r.duplicate_dispatches == 0
    assert r.missed_incidents == ()
    assert r.dispatch_rows == r.true_incidents == 12


def test_ac3_multilingual_near_duplicates_merge_and_ambiguous_go_to_review(gw):
    rid, _, r = run(gw, Mode.PROTECTED, chaos=False)
    by_message = {m: i.incident_id for i in gw.incidents(rid) for m in i.message_ids}
    assert by_message["M01"] == by_message["M02"] == by_message["M03"] == by_message["M04"]   # en, es, vi, typo
    assert by_message["M05"] == by_message["M06"] != by_message["M01"]                         # 1428 is next door
    assert {e.subject for e in gw.review_queue(rid)} == {"M23", "M24", "M25"}
    assert (r.merge_precision, r.merge_recall, r.assignment_accuracy) == (1.0, 1.0, 1.0)


def test_ac4_rejection_is_logged_and_nothing_is_dispatched_for_it(gw):
    rid, status, r = run(gw, Mode.PROTECTED, chaos=False, decide=lambda p: p.incident_id != "INC-M18")
    assert status == "SUCCEEDED"
    assert "INC-M18" not in {row.incident_id for row in gw.ledger(rid)}
    assert r.rejected == 1
    assert r.dispatch_rows == 11
    assert r.missed_incidents == ()           # a human said no: not a silent miss


def test_fr7_unanswered_approvals_time_out_into_escalation(gw):
    rid, status, r = run(gw, Mode.PROTECTED, chaos=False, decide=lambda p: None, timeout_s=5)
    assert status == "SUCCEEDED"
    assert r.escalated == 12
    assert gw.ledger(rid) == []               # NFR-4: no dispatch without approval


def test_ac6_crash_does_not_repay_model_calls(gw):
    _, _, clean = run(gw, Mode.PROTECTED, chaos=False)
    _, _, crashed = run(gw, Mode.PROTECTED, chaos=True)
    assert crashed.model_calls_repaid == 0
    assert crashed.model_calls == clean.model_calls
    assert crashed.tokens_out == clean.tokens_out


def test_fr12_every_message_and_attempt_is_logged(gw):
    rid, _, _ = run(gw, Mode.PROTECTED)
    events = gw.events(rid)
    assert {e.subject for e in events if e.step.startswith("decision:")} == {f"M{i:02d}" for i in range(1, 31)}
    assert sum(e.outcome is Outcome.DEDUPLICATED for e in events) >= 1       # a retried write became a no-op
    assert sum(e.step.startswith("approval-decision:") for e in events) >= 12


@pytest.mark.parametrize("seed", range(20))
def test_ac7_twenty_seeded_runs_zero_duplicates_zero_missed(gw, seed):
    _, status, r = run(gw, Mode.PROTECTED, seed=seed)
    assert status == "SUCCEEDED"
    assert r.chaos_fired == 9
    assert r.duplicate_dispatches == 0
    assert r.missed_incidents == ()
    assert r.model_calls_repaid == 0
