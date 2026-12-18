import unittest, numpy as np
from nfl_projection_ablation import history_engine, result_metrics
from nba_projection_ablation import pool_from_json
class AblationTests(unittest.TestCase):
    def test_history_weights_no_projection(self):
        source="""def profile(rows, roles):
        def best(options):
            return str(max(options, key=lambda r: float(r.get('Projection', 0)))['Name']) if options else None
        def weights(group, field, history_weight):
            return [r['Projection'] for r in group]
        rec_w = weights(rows, 'targets', .25)
        players=rows
        def position(r):return r['Position']
        projected_qbs=[r for r in players if position(r)=='QB' and float(r.get('Projection',0))>0]
        return rec_w,best(rows),projected_qbs
"""
        namespace={'np':np};exec(history_engine(source),namespace)
        rows=[{'Name':'a','Position':'WR'},{'Name':'b','Position':'WR'}]
        w,_,_=namespace['profile'](rows,{'a':{'targets':3},'b':{'targets':1}})
        np.testing.assert_array_equal(w,[.75,.25])
        np.testing.assert_array_equal(namespace['profile'](rows,{})[0],[.5,.5])
        self.assertFalse('Projection' in history_engine(source))
    def test_reject_changed_engine(self):
        with self.assertRaises(ValueError):history_engine('def different_engine():pass')
    def test_matched_metrics(self):
        m=result_metrics(np.array([[1.,2.],[3.,4.]]),np.array([2.,3.]),np.array([2.,3.]),np.array(['QB','QB']))
        self.assertEqual(m['sim_mae'],0);self.assertEqual(m['n'],2);self.assertEqual(m['positions']['QB']['n'],2)
    def test_nba_archived_attrs(self):
        p=pool_from_json({'rows':[['001',3]],'columns':['Player ID','Projected Minutes'],'dtypes':{'Player ID':'object','Projected Minutes':'float64'},'attrs':{'nba_variable_minutes':True}})
        self.assertEqual(p['Player ID'][0],'001');self.assertEqual(p['Projected Minutes'].dtype,np.dtype('float64'));self.assertTrue(p.attrs['nba_variable_minutes'])
if __name__=='__main__':unittest.main()
