"""Archived candidate generation versus ranking diagnostic, not deployable selection.
Uses realized scores only after pre-lock rank has been fixed; oracle is descriptive.
"""
import argparse,json
import numpy as np
from fd_full_joint_challenger import archive,official
from fd_full_salary_challenger import SLOTS
def audit(csvpath,zippath,threshold):
    p,c,_,_=archive(zippath);s=official(csvpath);m=dict(zip(p.Name,p.FD_ID))
    actual=np.array([sum(s.get(m[n],np.nan) for n in row) for row in c[list(SLOTS)].to_numpy()])
    best=int(np.nanargmax(actual))
    rank=int(np.flatnonzero(np.argsort(-c.Top1.to_numpy(),kind='stable')==best)[0]+1)
    result=dict(candidate_count=len(c),known_actuals=int(np.isfinite(actual).sum()),actual_top1_threshold=threshold,candidates_actual_top1=int(np.sum(actual>=threshold)),oracle_best_score=float(actual[best]),oracle_best_archived_top1_rank=rank,oracle_top150_mean=float(np.sort(actual[np.isfinite(actual)])[-150:].mean()),archived_rank_metrics={})
    for metric in ['Top1','Expected ROI (%)','SimMean','SimP95','SimP99']:
        if metric in c:
            ix=np.argsort(-c[metric].to_numpy(),kind='stable')[:150]
            result['archived_rank_metrics'][metric]=dict(actual_top1_count=int(np.sum(actual[ix]>=threshold)),actual_mean=float(np.nanmean(actual[ix])),actual_best=float(np.nanmax(actual[ix])),known_actuals=int(np.isfinite(actual[ix]).sum()))
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--pair',nargs=3,action='append',required=True);a=p.parse_args()
    print(json.dumps({'classification':'TUNING hindsight diagnostic; no promotion or portfolio constraints','results':[dict(contest=z.split('Full_Roster_')[1].split('_')[0],**audit(c,z,float(t))) for c,z,t in a.pair]},indent=2))
