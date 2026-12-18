"""Prior-date-only TUNING spread calibration diagnostic from replay checkpoint.
Never deploys parameters. Does not certify a production outcome generator.
"""
import argparse,collections as C,json
from nightly_replay import load,atomic
GRID=('0.8','1.0','1.15','1.3','1.5')
KEYS=('crps','coverage80','coverage90')
def average(rows):
    return {k:sum(r[k] for r in rows)/len(rows) for k in KEYS}
def evaluate(rows,min_dates=3):
    groups=C.defaultdict(list)
    for r in rows:
        if set(r['width_grid'])!=set(GRID):raise ValueError('unexpected calibration grid')
        groups[r['date']].append(r)
    dates=sorted(groups);folds=[]
    def metrics(date,scale):
        return average([r['width_grid'][scale] for r in groups[date]])
    for index,date in enumerate(dates):
        if index<min_dates:continue
        prior=dates[:index]
        best=min(GRID,key=lambda s:(sum(metrics(d,s)['crps'] for d in prior)/len(prior),abs(float(s)-1)))
        folds.append(dict(date=date,training_dates=prior,scale=best,baseline=metrics(date,'1.0'),challenger=metrics(date,best)))
    if not folds:return {'status':'INSUFFICIENT_PRIOR_DATES','dates':len(dates),'folds':[]}
    baseline=average([f['baseline'] for f in folds]);challenger=average([f['challenger'] for f in folds])
    return {'status':'TUNING_IMPROVEMENT' if challenger['crps']<baseline['crps'] else 'TUNING_NO_IMPROVEMENT','dates':len(dates),'folds':folds,'baseline':baseline,'challenger':challenger,'promotion':'BLOCKED: independent holdouts and actual engine integration not verified'}
def report(state):
    by=C.defaultdict(list)
    for rec in state['records'].values():
        if 'audit' in rec:
            r=rec['audit'];by[r['sport']+' '+r['site']+' '+r['format']].append(r)
    return {'scope':'prior-date TUNING calibration diagnostic; no score rescaling in production','formats':{k:evaluate(v) for k,v in sorted(by.items())}}
def main():
    p=argparse.ArgumentParser();p.add_argument('--checkpoint',required=True);p.add_argument('--report',required=True);a=p.parse_args();r=report(load(a.checkpoint));atomic(a.report,r)
    print(json.dumps({k:{'status':v['status'],'dates':v['dates'],'baseline':v.get('baseline'),'challenger':v.get('challenger')} for k,v in r['formats'].items()}))
if __name__=='__main__':main()
