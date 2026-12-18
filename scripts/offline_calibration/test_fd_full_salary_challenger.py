import unittest
from collections import Counter
import numpy as np
from fd_full_salary_challenger import BINS,CAP,parse,validate,resample,experiment,canon
import datetime as dt
class TestFullRoster(unittest.TestCase):
    def setUp(self):
        positions=['QB','RB','RB','WR','WR','WR','TE','RB','D']
        self.k=tuple(f'1-{i}' for i in range(9))
        self.pool={i:(6000,p,'ABC'[j%3],'B') for j,(i,p) in enumerate(zip(self.k,positions))}
        self.line=', '.join(f'{p} Player {j} ({i})' for j,(i,p) in enumerate(zip(self.k,positions)))
    def test_slots(self):
        self.assertEqual(parse(self.line,self.pool),(self.k,54000))
        with self.assertRaises(ValueError):parse(self.line.replace('QB Player','WR Player'),self.pool)
    def test_duplicates_and_cap(self):
        with self.assertRaises(ValueError):validate(self.k[:-1]+(self.k[0],),self.pool)
        p={i:(7000,*v[1:]) for i,v in self.pool.items()}
        with self.assertRaises(ValueError):validate(self.k,p)
        self.assertEqual(canon(self.k),canon(tuple(reversed(self.k))))
    def test_group_counts_support_identity(self):
        s=np.array([60000,59900,59600,59800]*4);g=['a']*8+['b']*8
        t=np.zeros(len(BINS)-1);t[0]=.5;t[-1]=.5
        ix,m=resample(s,g,t,mix=0)
        np.testing.assert_array_equal(np.sort(ix),np.arange(len(s)))
        ix,m=resample(s,g,t)
        self.assertAlmostEqual(m,.5)
        self.assertEqual(Counter(g[i] for i in ix),Counter(g))
        self.assertTrue(np.all(s[ix]<=CAP))
        np.testing.assert_array_equal(ix,resample(s,g,t)[0])
    def test_chronological(self):
        d=dict(lock=dt.datetime(2026,12,1),cid='a',slate='Main')
        with self.assertRaises(ValueError):experiment([d],d)
if __name__=='__main__':unittest.main()
