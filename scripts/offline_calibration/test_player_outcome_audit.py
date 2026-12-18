import unittest, tempfile, os, datetime as dt
import numpy as np
import pandas as pd
from summarize_outcome_audit import walk_forward
from player_outcome_audit import score_rows,width_grid,read_official,locktime
class OutcomeTests(unittest.TestCase):
    def test_crps_and_point_forecast(self):
        a=np.array([[0.,1.],[2.,3.]])
        m,_=score_rows(a,np.array([1.,2.]),np.array([1.,2.]),['QB','RB'])
        self.assertAlmostEqual(m['crps'],.5);self.assertEqual(m['sim_mae'],0.)
    def test_width_identity(self):
        a=np.arange(20.).reshape(10,2);y=np.array([2.,15.])
        m,_=score_rows(a,y,np.array([1.,2.]),['QB','RB'])
        self.assertAlmostEqual(width_grid(a,y)['1.0']['crps'],m['crps'])
    def test_role_multiplier_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            f=os.path.join(d,'a.csv')
            with open(f,'w') as h:h.write('Player,Roster Position,FPTS\nA (1-2),MVP,15\nA (1-2),FLEX,10\nB (1-3),FLEX,5\nB (1-3),MVP,20\n')
            scores,_,conflicts=read_official(f,'FanDuel')
            self.assertEqual(scores,{'1-2':10.});self.assertEqual(conflicts,1)
    def test_lock(self):
        p=pd.DataFrame({'Game Info':['KC@SEA 11/01/2026 01:00PM ET','BUF@LAR 11/01/2026 04:25PM ET']})
        lock,_=locktime(p,{},'NFL','DraftKings')
        self.assertEqual(lock.isoformat(),'2026-11-01T13:00:00-05:00')
    def test_walk_forward_date_isolation(self):
        def row(d,b,c):return dict(date=d,width_grid={'1.0':dict(crps=b,coverage80=.8,coverage90=.9),'1.3':dict(crps=c,coverage80=.8,coverage90=.9)})
        rs=[row('2026-11-01',1,2),row('2026-11-02',1,2),row('2026-11-03',1,2),row('2026-11-04',100,0),row('2026-11-04',100,0)]
        w=walk_forward(rs);self.assertEqual(len(w),1);self.assertEqual(w[0]['scale'],'1.0');self.assertNotIn(w[0]['date'],w[0]['train_dates'])
    def test_constant_spearman(self):
        m,_=score_rows(np.ones((3,2)),np.ones(2),np.ones(2),['QB','RB'])
        self.assertIsNone(m['spearman'])
if __name__=='__main__':unittest.main()
