"""Equal date-weighted summaries and prior-only width challenger.
Same date and format never spans training/test. TUNING only.
"""
import argparse,collections as C,json
import numpy as np
def mean(rows,keys):
    return {k:float(np.mean([r[k] for r in rows])) for k in keys}
def date_means(rows,section,keys):
    by=C.defaultdict(list)
    for r in rows:
        if r.get(section):by[r['date']].append(r[section])
    return mean([mean(v,keys) for v in by.values()],keys)
def walk_forward(rs):
    by=C.defaultdict(list)
    for r in rs:by[r['date']].append(r)
    dates=sorted(by);result=[]
    for i,date in enumerate(dates):
        if i<3:continue
        old=[by[x] for x in dates[:i]]
        # Fixed grid, choose only from previous dates (no same-date leakage).
        scales=rs[0]['width_grid'].keys()
        chosen=min(scales,key=lambda s:np.mean([np.mean([r['width_grid'][s]['crps'] for r in group]) for group in old]))
        keys=['crps','coverage80','coverage90']
        result.append(dict(date=date,train_dates=dates[:i],scale=chosen,baseline=mean([r['width_grid']['1.0'] for r in by[date]],keys),challenger=mean([r['width_grid'][chosen] for r in by[date]],keys)))
    return result
def summarize(d):
    groups=C.defaultdict(list)
    for r in d['results']:groups[(r['site'],r['format'])].append(r)
    out={}
    keys=['sim_mae','projection_mae','sim_rmse','projection_rmse','sim_bias','projection_bias','anchor_mae','crps','coverage50','coverage80','coverage90','above_p95','below_p05','actual_zero_rate','sim_zero_rate']
    for (site,fmt),rs in groups.items():
        wf=walk_forward(rs);positions={}
        for pos in sorted({p for r in rs for p in r['positions']}):
            ps=[dict(date=r['date'],m=r['positions'][pos]) for r in rs if pos in r['positions']]
            positions[pos]=dict(observations=sum(r['m']['n'] for r in ps),**date_means(ps,'m',['sim_mae','projection_mae','sim_bias','coverage90','above_p95']))
        out[site+' '+fmt]=dict(contests=len(rs),dates=len({r['date'] for r in rs}),observations=sum(r['metrics']['n'] for r in rs),positive_projection_pool=sum(r['positive_projection_pool'] for r in rs),positive_projection_matches=sum(r['positive_projection_matches'] for r in rs),metrics=date_means(rs,'metrics',keys),high_projection=date_means(rs,'high_projection',keys),positions=positions,walk_forward=wf,walk_forward_summary={s:mean([r[s] for r in wf],['crps','coverage80','coverage90']) for s in ('baseline','challenger')} if wf else None)
    return dict(sport=d['sport'],discovered=d['discovered'],verified=len(d['results']),blocked=d['blocked'],formats=out)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('inputs',nargs='+');a=p.parse_args()
    print(json.dumps({'classification':'TUNING descriptive; affine width diagnostic is not a production generator; no holdout claim','sports':[summarize(json.load(open(f))) for f in a.inputs]},indent=2))
