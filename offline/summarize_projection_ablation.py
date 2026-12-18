"""Aggregate TUNING descriptive metrics; same-date/site duplicates are not independent."""
import collections as C,json,glob,pathlib
METRICS=('sim_mae','sim_rmse','sim_bias','crps','coverage90','anchor_mae')
def aggregate(rows,arms):
    def summary(rs):
        return {arm:{m:(sum(r[arm][m]*r[arm]['n'] for r in rs)/sum(r[arm]['n'] for r in rs)) for m in METRICS} for arm in arms}
    dates=C.defaultdict(list);formats=C.defaultdict(list)
    for r in rows:
        dates[r['date']].append(r);formats[r.get('format',r['site'])].append(r)
    bydate={d:summary(rs) for d,rs in sorted(dates.items())}
    return dict(verified=len(rows),matched_rows=sum(r['A']['n'] for r in rows),unique_dates=len(dates),weighted=summary(rows),equal_date={arm:{m:sum(v[arm][m] for v in bydate.values())/len(bydate) for m in METRICS} for arm in arms},by_format={fmt:dict(n=len(rs),matched_rows=sum(r['A']['n'] for r in rs),metrics=summary(rs)) for fmt,rs in sorted(formats.items())},contests=[{k:v for k,v in r.items() if k not in arms}|{a:{k:v for k,v in r[a].items() if k!='positions'} for a in arms} for r in sorted(rows,key=lambda r:r['contest'])])
def main():
    n=json.load(open('offline/nfl_projection_ablation_results.json'));nr=n['results'];b=[json.load(open(p)) for p in glob.glob('offline/nba_projection_ablation_*.json')]
    nvalid=[x for x in nr if x.get('exact_A')];bvalid=[x for x in b if x.get('exact_A')]
    result=dict(classification='TUNING; not independent holdouts; player projection-based eligibility retained; no live promotion',NFL=dict(aggregate(nvalid,'ABC'),blocked=[x for x in nr if 'error' in x],arms={k:n[k] for k in 'ABC'}),NBA=dict(aggregate(bvalid,'AB'),blocked=[x for x in b if 'error' in x],arms={'A':'exact archived construction and evaluation','B':'player projection fit disabled; prior role rates, provider minutes, eligible rotations and market calibration retained'}))
    pathlib.Path('offline/projection_ablation_summary.json').write_text(json.dumps(result,separators=(',',':'),allow_nan=False))
if __name__=='__main__':main()
