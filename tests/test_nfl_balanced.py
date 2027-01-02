import numpy as np
import pandas as pd
import unittest

from simmah_nfl_portfolio import BALANCED_METRIC, rank_balanced, select_for_app


class FakeStreamlit:
    def __init__(self):
        self.session_state = {'selected_fd_contest': {'id': 'test'}}
        self.messages = []

    def caption(self, message):
        self.messages.append(message)

    warning = error = info = caption


def choose(st, candidates, slots, count=1, controls=None, diversity=75, objective=BALANCED_METRIC):
    return select_for_app(st, candidates, slots, count, controls=controls or {},
                          diversity=diversity, site='FanDuel',
                          mode='Single Game' if 'MVP' in slots else 'Full Roster',
                          quality_metric=objective)


def test_rank_is_mean_of_percentile_ranks_not_raw_rates():
    data = pd.DataFrame({'QB': ['A','B','C','D'], 'RB': ['E','F','G','H'],
                         'Top1': [.08,.07,.06,.01], 'CashRate': [.1,.5,.9,.95]})
    ranked = rank_balanced(data, ['QB','RB'])
    expected = (data.Top1.rank(pct=True)+data.CashRate.rank(pct=True))/2
    pd.testing.assert_series_equal(ranked.set_index('QB')[BALANCED_METRIC].sort_index(),
                                   expected.set_axis(data.QB).sort_index(), check_names=False)


def test_se_uses_actual_balanced_selection_and_ignores_auto_diversity():
    data = pd.DataFrame({'QB': ['A','B','C'], 'RB': ['D','E','F'],
                         'Top1': [.08,.07,.01], 'CashRate': [.1,.7,.6]})
    st = FakeStreamlit()
    for diversity in [75, 100]:
        winner = choose(st, data, ['QB','RB'], diversity=diversity)
        assert winner.QB.tolist() == ['B']
        assert winner.attrs['automatic_cap_pct'] == 100
        assert winner.attrs['actual_quality_loss'] == 0
    faded = choose(st, data, ['QB','RB'], controls={'B': {'Fade': True}, 'A': {'Lock': True}})
    assert faded.QB.tolist() == ['A']


def test_roi_then_canonical_tie_break_and_role_limits():
    data = pd.DataFrame({'MVP': ['C','A','B'], 'FLEX1': ['B','C','A'],
                         'Top1': [.05]*3, 'CashRate': [.40]*3,
                         'Expected ROI (%)': [2.,1.,2.]})
    st = FakeStreamlit()
    assert choose(st,data,['MVP','FLEX1']).MVP.tolist() == ['B']
    assert choose(st,data,['MVP','FLEX1'],controls={'B':{'MVP Max %': 0}}).MVP.tolist() == ['C']


def test_invalid_probabilities_are_not_silently_used():
    d = pd.DataFrame({'QB':['A'], 'RB':['B'], 'Top1':[.1]})
    with unittest.TestCase().assertRaises(ValueError):
        rank_balanced(d,['QB','RB'])
    d['CashRate'] = np.nan
    with unittest.TestCase().assertRaises(ValueError):
        rank_balanced(d,['QB','RB'])
    d['CashRate'] = 2.
    with unittest.TestCase().assertRaises(ValueError):
        rank_balanced(d,['QB','RB'])


def test_150_entries_respect_quality_and_exposure_budget_and_switching_objective():
    rng=np.random.default_rng(42)
    # 150 different legal-sized roster keys with generous support.
    # Each player appears in a small fraction of lineups.
    slots=['QB','RB1','RB2','WR1','WR2','WR3','TE','FLEX','D']
    n=180
    data=pd.DataFrame([[f'{slot}-{(i+(i//30)*j)%30:02}' for j,slot in enumerate(slots)]
                       for i in range(n)], columns=slots)
    data['Top1']=rng.uniform(.001,.2,n)
    data['CashRate']=rng.uniform(.05,.9,n)
    st=FakeStreamlit()
    picked=choose(st,data,slots,count=150)
    assert len(picked)==150 and picked[slots].drop_duplicates().shape[0]==150
    assert picked.attrs['actual_quality_loss'] <= .05
    assert picked.attrs['max_exposure_pct'] <= picked.attrs['automatic_cap_pct']
    assert picked.attrs['quality_metric'] == BALANCED_METRIC
    ordinary=choose(st,data,slots,count=150,objective='Top1')
    assert len(ordinary)==150 and ordinary.attrs.get('quality_metric') != BALANCED_METRIC
    assert BALANCED_METRIC not in ordinary


def test_se_selection_rejects_impossible_controls():
    d=pd.DataFrame({'QB':['A'], 'RB':['B'], 'Top1':[.1], 'CashRate':[.4]})
    st=FakeStreamlit()
    assert choose(st,d,['QB','RB'],controls={'A':{'Max Exposure %':60}}) is None
    assert any('no limits relaxed' in m for m in st.messages)


if __name__ == "__main__":
    suite = unittest.TestSuite(unittest.FunctionTestCase(func) for name,func in sorted(globals().items()) if name.startswith("test_"))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
