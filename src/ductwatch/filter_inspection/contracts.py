from dataclasses import dataclass, replace

RISK_CUTOFF = 0.6
LINE_FLOOR = 0.


@dataclass(frozen=True, slots=True)
class Policy:
    capacity: int
    group_quota: int
    trigger: float

    @classmethod
    def select(cls, capacity, mode):
        if type(capacity) is not int or not 1 <= capacity <= 60:
            raise ValueError('本班额度须在 1 至 60 之间')
        if mode == 'balanced':
            per_group = max(3, (capacity*3 + 4)//5)
            return cls(capacity, per_group, RISK_CUTOFF)
        if mode == 'focus':
            return cls(capacity, capacity, RISK_CUTOFF * .92)
        raise ValueError('未知复核策略')

    def at_line(self, line):
        if type(line) not in (int, float) or not LINE_FLOOR <= line <= RISK_CUTOFF:
            raise ValueError('复核风险线须在 0 至 0.60 之间')
        return replace(self, trigger=float(line))


@dataclass(frozen=True, slots=True)
class LineTrial:
    line: float
    dispatched: int
    anomalies: int
    normal_cost: int


@dataclass(frozen=True, slots=True)
class LineReview:
    base_line: float
    effective_line: float
    adopted: bool
    reason: str
    confirmed: int
    trials: tuple[LineTrial, ...]

    def __post_init__(self):
        if self.effective_line > self.base_line:
            raise ValueError('风险线只能放宽，不能收紧')
        if self.adopted and self.effective_line >= self.base_line:
            raise ValueError('换线须低于基准线')
        if self.confirmed < 0 or not self.trials:
            raise ValueError('定线缺少回放实绩或对照记录')


@dataclass(frozen=True, slots=True)
class RuleNotice:
    rule_id: str
    meaning: str
    hard: bool = False


@dataclass(frozen=True, slots=True)
class Job:
    key: str
    cohort: str
    estimate: float
    lower: float | None
    upper: float | None
    cost: int
    state: str
    reason: str
    summary: str
    priority: float
    rule_hits: tuple[str, ...]

    def change(self, state, reason, summary):
        return replace(self, state=state, reason=reason, summary=summary)


@dataclass(frozen=True, slots=True)
class Plan:
    jobs: tuple[Job, ...]
    capacity: int
    balance: int
    used_by_group: tuple[tuple[str, int], ...]
