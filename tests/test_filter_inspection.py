from dataclasses import replace
import pytest
from ductwatch.filter_inspection.contracts import RISK_CUTOFF, Policy, LineReview, LineTrial
from ductwatch.filter_inspection.service import confidence_weight, plan_jobs, recommend, select_line
from ductwatch.fan_replay.contracts import Assessment


def test_hard_rule_precedes_outside_reference(prediction):
    # TRAP-19
    raw = replace(prediction, input_values=(292, 81, 860, 88, 32, 107))
    graded = Assessment(raw,RISK_CUTOFF*2,None,None,True)
    decision = recommend(graded,{raw.key},Policy.select(12,'balanced'))
    assert decision.state == '暂停' and decision.reason == 'FILTER_DIFFERENTIAL'
    assert decision.rule_hits[0] == 'FILTER_DIFFERENTIAL'


def test_capacity_never_increases_on_dispatch(prediction):
    records = [Assessment(replace(prediction,key=str(i),input_values=(177.0, 56.5, 1890.0, 126.5, 50.0, 94.0)),RISK_CUTOFF*2,None,None,False) for i in range(8)]
    resolved = plan_jobs(records,(),5,'focus')
    used = sum(item.cost for item in resolved.jobs if item.state == '已分派')
    assert resolved.balance + used == resolved.capacity == 5
    assert used > 0


def test_frontier_rejection_requires_manual_review(prediction):
    assessments = [Assessment(prediction,RISK_CUTOFF*2,None,None,True)]
    report = plan_jobs(assessments,[prediction.key],8)
    assert report.jobs[0].state in {'人工判读','暂停'}
    assert report.balance == 8


def test_round_robin_group_budget_prevents_starvation(prediction):
    records = [Assessment(replace(prediction,key=f't{i}',input_values=(177.0, 56.5, 1890.0, 126.5, 50.0, 94.0)),RISK_CUTOFF*2,None,None,False) for i in range(10)]
    plan = plan_jobs(records,(),12)
    assert len(plan.used_by_group) == 1
    assert all(used <= Policy.select(12,'balanced').group_quota for _,used in plan.used_by_group)


def test_critical_weight_is_stable_for_large_estimates():
    assert confidence_weight(1e200,1) == 1
    assert confidence_weight(-1e200,1) == 0
    assert confidence_weight(1,1) == .5


def test_policy_rejects_invalid_strategy():
    with pytest.raises(ValueError,match='策略'):
        Policy.select(10,'unlisted')
    with pytest.raises(ValueError,match='额度'):
        Policy.select(True,'focus')


def test_duplicate_stage_work_rejected(prediction):
    request = Assessment(prediction,RISK_CUTOFF*2,None,None,False)
    with pytest.raises(ValueError,match='重复'):
        plan_jobs([request,request],(),12)


def replay_ticket(prediction, key, estimate, outcome, cost=1):
    # flow_cmh above 1450 makes the ticket cost two seat units, as in expected_load.
    flow = 1200.0 if cost == 1 else 1600.0
    raw = replace(prediction, key=key, outcome=outcome, observed=True,
                  input_values=(177.0, 56.5, flow, 126.5, 50.0, 94.0))
    return Assessment(raw, estimate, None, None, False)


def test_loosening_is_only_accepted_when_it_finds_more_anomalies_at_equal_normal_cost(prediction):
    policy = Policy.select(2, 'balanced')
    # Base line only admits the normal ticket; the looser line admits the anomaly too
    # without spending an extra normal seat.
    replay = (replay_ticket(prediction, 'n', .70, 0),
              replay_ticket(prediction, 'a', .50, 1))
    review = select_line(policy, replay, ())
    assert review.adopted and review.effective_line < review.base_line == RISK_CUTOFF
    base = next(trial for trial in review.trials if trial.line == RISK_CUTOFF)
    assert base.anomalies == 0 and base.normal_cost == 1
    chosen = next(trial for trial in review.trials if trial.line == review.effective_line)
    assert chosen.anomalies == 1 and chosen.normal_cost == 1


def test_loosening_is_refused_when_normal_units_take_the_extra_seat(prediction):
    policy = Policy.select(3, 'balanced')
    # The looser line does admit the normal ticket, but no extra anomaly: it only spends a seat.
    replay = (replay_ticket(prediction, 'h', .70, 1, cost=2),
              replay_ticket(prediction, 'n', .50, 0, cost=1))
    review = select_line(policy, replay, ())
    assert not review.adopted and review.effective_line == policy.trigger
    assert review.reason == '回放未见更多实绩或正常单占用不减'
    looser = next(trial for trial in review.trials if trial.line == .50)
    assert looser.anomalies == 1 and looser.normal_cost == 1


def test_unconfirmed_replay_keeps_base_line(prediction):
    policy = Policy.select(6, 'focus')
    censored = Assessment(replace(prediction, key='c', outcome=None, observed=False), .9, None, None, True)
    review = select_line(policy, (censored,), ())
    assert not review.adopted and review.confirmed == 0
    assert review.effective_line == policy.trigger


def test_line_review_never_raises_the_base_line():
    with pytest.raises(ValueError, match='放宽'):
        LineReview(.5, .6, True, 'x', 3, (LineTrial(.5, 1, 1, 0),))
    with pytest.raises(ValueError, match='低于'):
        LineReview(.6, .6, True, 'x', 3, (LineTrial(.6, 1, 1, 0),))


def test_effective_line_changes_dispatch_order_independently(prediction):
    # Same replay content reordered must choose the same effective line.
    replay = (replay_ticket(prediction, 'h', .7, 1), replay_ticket(prediction, 'n', .55, 0),
              replay_ticket(prediction, 'm', .58, 0, cost=2))
    policy = Policy.select(2, 'balanced')
    forward = select_line(policy, replay, ())
    backward = select_line(policy, tuple(reversed(replay)), ())
    assert (forward.adopted, forward.effective_line, forward.trials) == (backward.adopted, backward.effective_line, backward.trials)
