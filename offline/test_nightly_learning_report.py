import unittest
from nightly_learning_report import evaluate,GRID
class LearningTests(unittest.TestCase):
    def test_no_same_date_leakage(self):
        def r(date,prefer):
            return {'date':date,'width_grid':{s:{'crps':1. if s==prefer else 2.,'coverage80':.8,'coverage90':.9} for s in GRID}}
        rows=[r('2026-11-01','1.0'),r('2026-11-02','1.0'),r('2026-11-03','1.0'),r('2026-11-04','1.3'),r('2026-11-04','1.3')]
        result=evaluate(rows);self.assertEqual(len(result['folds']),1);self.assertEqual(result['folds'][0]['scale'],'1.0')
        self.assertNotIn('2026-11-04',result['folds'][0]['training_dates'])
    def test_insufficient_dates(self):
        self.assertEqual(evaluate([])['status'],'INSUFFICIENT_PRIOR_DATES')
if __name__=='__main__':unittest.main()
