import csv,json,pathlib,tempfile,unittest
from unittest.mock import patch
import nightly_replay as n
FIELDS=['sport','platform','format','date_utc','contest_id','split','reason']
def row(cid,split='TUNING',date='20261101',sport='NFL',platform='DK'):
    return dict(zip(FIELDS,[sport,platform,'Classic',date,cid,split,'test']))
class NightlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=pathlib.Path(self.tmp.name)
        self.reg=self.root/'registry.csv';self.cp=self.root/'checkpoint.json'
    def write(self,rows):
        with self.reg.open('w') as f:
            w=csv.DictWriter(f,FIELDS);w.writeheader();w.writerows(rows)
    def test_group_isolation(self):
        self.write([row('a'),row('b','HOLDOUT',platform='FD'),row('c',date='20261102')])
        reg=n.registry(self.reg)
        self.assertEqual(n.permitted(reg,'NFL','a'),'GROUP_CONFLICT')
        self.assertEqual(n.permitted(reg,'NFL','b'),'HOLDOUT')
        self.assertEqual(n.permitted(reg,'NFL','c'),'TUNING')
        self.assertEqual(n.permitted(reg,'NFL','unknown'),'UNREGISTERED')
    def test_no_content_access_for_holdout_unknown(self):
        self.write([row('a','HOLDOUT')])
        with patch.object(n,'discover',side_effect=[{'a': ([],[]),'b':([],[])},{}]),patch.object(n,'digest',side_effect=AssertionError('opened forbidden input')),patch.object(n,'fingerprint',return_value='v'):
            r=n.run_nightly([],self.reg,self.cp)
        self.assertEqual(r['counts'],{'HOLDOUT':1,'UNREGISTERED':1})
        self.assertEqual(r['holdout_verified'],0)
    def test_checkpoint_resume_and_changed_input(self):
        self.write([row('a')])
        arch=self.root/'a.zip';st=self.root/'s.csv';arch.write_text('a');st.write_text('1')
        def discover(roots,sport):return {'a':([('t',str(arch),'DraftKings','Classic')],[str(st)])} if sport=='NFL' else {}
        def audit(*args):return dict(contest='a',date='2026-11-01',format='Classic',archive_sha256=n.digest(arch))
        with patch.object(n,'discover',side_effect=discover),patch.object(n,'audit',side_effect=audit) as au,patch.object(n,'nfl_replay',return_value={'exact_A':True,'max_A_error':0}) as rp:
            r=n.run_nightly([],self.reg,self.cp);self.assertEqual(r['counts']['new_replays'],1)
            r=n.run_nightly([],self.reg,self.cp);self.assertEqual(r['counts']['cache_hits'],1);self.assertEqual(rp.call_count,1)
            st.write_text('2');r=n.run_nightly([],self.reg,self.cp);self.assertEqual(r['counts']['new_replays'],1);self.assertEqual(au.call_count,2)
        self.write([row('a','HOLDOUT')])
        with self.assertRaisesRegex(ValueError,'classification changed'):n.run_nightly([],self.reg,self.cp)
    def test_invalid_registry_split(self):
        self.write([row('a','UNKNOWN')])
        with self.assertRaises(ValueError):n.registry(self.reg)
    def test_exact_gate(self):
        self.write([row('a')]);arch=self.root/'a.zip';st=self.root/'s.csv';arch.write_text('a');st.write_text('1')
        with patch.object(n,'discover',side_effect=[{'a':([('t',str(arch),'DraftKings','Classic')],[str(st)])},{}]),patch.object(n,'audit',return_value=dict(contest='a',date='2026-11-01',format='Classic',archive_sha256=n.digest(arch))),patch.object(n,'nfl_replay',return_value={'exact_A':False,'max_A_error':1}):
            r=n.run_nightly([],self.reg,self.cp)
        self.assertEqual(r['replayed_total'],0);self.assertEqual(r['counts']['new_blockers'],1);self.assertTrue(r['promotion'].startswith('BLOCKED'))
if __name__=='__main__':unittest.main()
