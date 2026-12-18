import unittest,datetime as dt
from collections import Counter
import numpy as np
import pandas as pd
from fd_full_joint_challenger import proposals,quotas,select,learn,SEED
from fd_full_salary_challenger import hist,validate,group,CAP
class TestJoint(unittest.TestCase):
    def setUp(self):
        pos=['QB','RB','RB','WR','WR','WR','TE','RB','D']
        p=pd.DataFrame([(f'1-{i}-{j}',a,'ABC'[i%3],6000-100*j,10.) for i,a in enumerate(pos) for j in range(2)],columns=['FD_ID','Position','Team','Salary','Projection'])
        self.p=p
        pool={r.FD_ID:(r.Salary,r.Position,r.Team,'B') for r in p.itertuples()}
        key=tuple(p.FD_ID.iloc[::2])
        self.d=dict(keys=[key]*30,pool=pool,groups=[group(key,pool)]*30,os=np.repeat(54000,30),actual=np.repeat(54000,30),actualown=Counter(key*30),lock=dt.datetime(2026,12,6),slate='Main')
    def test_proposals_legal_preserve_construction(self):
        k,parent=proposals(self.d,self.p,draws=10)
        self.assertGreater(len(k),30)
        for row in k:
            key=tuple(self.p.FD_ID.iloc[row])
            self.assertLessEqual(validate(key,self.d['pool']),CAP)
            self.assertEqual(group(key,self.d['pool']),self.d['groups'][0])
    def test_paired_quota_and_no_reuse(self):
        k,parent=proposals(self.d,self.p,draws=10)
        cell,q,sal,missing,_=quotas(self.d,k,parent,self.p,hist(self.d['actual']))
        a=select(k,cell,q,len(self.p));b=select(k,cell,q,len(self.p),np.repeat(.5,len(self.p)))
        self.assertEqual(len(a),30);self.assertEqual(len(set(b)),30)
        np.testing.assert_array_equal(np.bincount(cell[a],minlength=len(q)),q)
        np.testing.assert_array_equal(np.bincount(cell[b],minlength=len(q)),q)
        np.testing.assert_array_equal(a,select(k,cell,q,len(self.p)))
    def test_no_same_day_training(self):
        with self.assertRaises(ValueError):learn([(self.d,self.p)],self.d,self.p)
    def test_role_totals(self):
        t=dict(self.d,lock=dt.datetime(2026,11,29))
        y,_=learn([(t,self.p)],self.d,self.p)
        self.assertAlmostEqual(y.sum(),9.)
        self.assertTrue(np.all((y>=0)&(y<=1)))
if __name__=='__main__':unittest.main()
