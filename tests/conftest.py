import pytest
from dataclasses import replace

from lensbench.workflow import PairWorklistDesk


@pytest.fixture(scope='session')
def pair_worklist_desk():
    return PairWorklistDesk()


@pytest.fixture
def visible(pair_worklist_desk):
    return next(iter(pair_worklist_desk.active_lens_envelopes.values()))


@pytest.fixture
def pair_worklist_eligible(pair_worklist_desk):
    return next(pair_worklist_desk.active_lens_envelopes[item['key']] for item in pair_worklist_desk.pair_worklist()['rows'] if item['status'] == 'scheduled')
