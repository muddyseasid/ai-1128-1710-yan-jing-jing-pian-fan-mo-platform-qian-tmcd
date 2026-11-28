from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PairWorklistCapacity:
    total: int
    pair_worklist_channels: tuple[int, ...]
    area_limit: int

    def __post_init__(self):
        if self.total < 0 or self.area_limit < 1 or any(value < 0 for value in self.pair_worklist_channels):
            raise ValueError('invalid_capacity')


@dataclass(frozen=True, slots=True)
class PairWorklistCandidate:
    key: str
    bench_section: str
    refractive_class: str
    pair_worklist_resource_units: tuple[int, ...]
    clamp_units: int
    pair_worklist_priority: float
    pair_worklist_hold_reason: str | None
    rule: str
    pair_worklist_hours_left: float
    remake_priority: int

    def __post_init__(self):
        if len(self.pair_worklist_resource_units) != 3 or self.clamp_units < 1 or any(cost < 0 for cost in self.pair_worklist_resource_units):
            raise ValueError('invalid_work_cost')


@dataclass(frozen=True, slots=True)
class PairWorklistLine:
    propose_pair_worklist_line: PairWorklistCandidate
    status: str
    reason: str

    def lens_envelope_reference(self):
        item = self.propose_pair_worklist_line
        return {
            'key': item.key, 'area': item.bench_section, 'cohort': item.refractive_class,
            'costs': item.pair_worklist_resource_units, 'demand': item.clamp_units, 'status': self.status, 'reason': self.reason,
            'priority': round(item.pair_worklist_priority, 4), 'rule': item.rule, 'remaining_hours': item.pair_worklist_hours_left,
        }


@dataclass(frozen=True, slots=True)
class PairWorklist:
    rows: tuple[PairWorklistLine, ...]
    remaining: int
    pair_worklist_unused_channels: tuple[int, ...]
    pair_worklist_protected_units: tuple[int, ...]

    def pair_worklist_selected(self):
        return tuple(row for row in self.rows if row.status == 'scheduled')
