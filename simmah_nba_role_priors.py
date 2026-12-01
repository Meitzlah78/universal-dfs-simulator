"""Explicit historical position priors for players without individual NBA history."""
from simmah_nba_frame import data_view
from datetime import date
import numpy as np
import pandas as pd
from simmah_nba_roles import observations
from simmah_nba_pregame import ROLE_COLUMNS


def position_groups(position):
    groups=set()
    for p in str(position).upper().split('/'):
        if p in {'PG','SG','G'}:groups.add('G')
        elif p in {'SF','PF','F'}:groups.add('F')
        elif p=='C':groups.add('C')
        else:raise ValueError('Unsupported NBA position for role prior: '+p)
    return sorted(groups)


def fit_position_priors(games,before,minimum_minutes=1000):
    games=list(games)
    if minimum_minutes<=0 or not np.isfinite(minimum_minutes):raise ValueError('Positive prior sample floor required')
    # Validate the whole corpus before aggregating one game at a time.
    list(observations(games,before))
    totals={g:[0.,np.zeros(5)] for g in ('G','F','C')}
    for game in games:
        positions={str(r['athlete']['id']):r['athlete'].get('position',{}).get('abbreviation','')
                   for t in game['boxscore']['players'] for s in t['statistics'] for r in s['athletes']}
        for pid,minutes,values in observations([game],before):
            groups=position_groups(positions[pid])
            for group in groups:
                totals[group][0]+=minutes/len(groups)
                totals[group][1]+=values/len(groups)
    priors={g:{'minutes':m,'rates':(v/m).tolist()} for g,(m,v) in totals.items() if m>=minimum_minutes}
    if not priors:raise ValueError('Insufficient historical position observations')
    return {'before':str(before),'latest_game':max(g['date'] for g in games),
            'games':len(games),'event_ids':[g['event_id'] for g in games],
            'positions':priors,'source':'Completed ESPN NBA box scores; pooled per-minute position roles',
            'status':'experimental position prior, not an individual player forecast'}


def apply_position_priors(pool,model,slate_day):
    if date.fromisoformat(model['before'])>date.fromisoformat(slate_day) or date.fromisoformat(model['latest_game'])>=date.fromisoformat(model['before']):
        raise ValueError('Position prior would use future results')
    result=pool.copy()
    # Projection feeds can succeed while the minutes provider is unavailable.
    # Keep unknown minutes explicit; never manufacture a playable rotation.
    if 'Projected Minutes' not in result:result['Projected Minutes']=np.nan
    if 'Minutes Source' not in result:result['Minutes Source']='Missing'
    numeric_minutes=pd.to_numeric(result['Projected Minutes'],errors='coerce')
    numeric_projection=pd.to_numeric(result['Projection'],errors='coerce')
    sources=result.get('Projection Source',pd.Series('',index=result.index))
    # A source-covered reserve still uses real rotation time even when the
    # site's fantasy-point feed omits him. Retain him for basketball simulation
    # only; do not manufacture a projection or make him lineup-eligible.
    result['Rotation Only']=(numeric_projection.isna() & sources.eq('Missing') &
        numeric_minutes.between(0,48,inclusive='right') &
        ~result['Injury Status'].astype(str).str.upper().isin(['O','OUT','IR','SUSPENDED']))
    for c in ROLE_COLUMNS:
        if c not in result:result[c]=np.nan
        else:result[c]=pd.to_numeric(result[c],errors='coerce').to_numpy(dtype=float,na_value=np.nan)
    previous_sources=result.get('Role Rate Source')
    # Rebuild from frozen provider rates, never relabel a challenger as provider history.
    originals=result.attrs.get('nba_individual_source_rates',{})
    for i,row in result.iterrows():
        if str(row.get('Role Rate Source','')).startswith('Validated individual challenger '):
            from simmah_nba_learning import name_key
            original=originals.get(name_key(row.get('Name','')))
            if original is None:
                result.loc[i,ROLE_COLUMNS]=np.nan
            else:
                result.loc[i,ROLE_COLUMNS]=original

    result['Role Rate Source']='Missing'
    for i,row in data_view(result).iterrows():
        existing=np.asarray([row[c] for c in ROLE_COLUMNS],float)
        # All-zero event history cannot support a positive player projection.
        # Use the existing sourced position prior instead of excluding players.
        if (np.isfinite(existing).all() and (existing>=0).all() and existing.sum()>0
                and not (previous_sources is not None and str(previous_sources.at[i]).startswith('Learned historical roles '))):
            previous=str(previous_sources.at[i]) if previous_sources is not None else ''
            result.at[i,'Role Rate Source']=previous if previous.startswith('Position prior (') else 'Individual historical rates'
            continue
        try:
            projection=float(row.get('Projection',np.nan))
            minutes=float(row.get('Projected Minutes',np.nan))
            eligible=(np.isfinite(projection) and projection>0 or bool(row['Rotation Only'])) and np.isfinite(minutes) and 0<minutes<=48
        except (ValueError,TypeError):eligible=False
        if not eligible or str(row['Injury Status']).upper() in {'O','OUT','IR','SUSPENDED'}:continue
        groups=position_groups(row['Position'])
        if any(g not in model['positions'] for g in groups):raise ValueError('Position prior is unavailable for '+str(row.get('Name',row['Player ID'])))
        rates=np.mean([model['positions'][g]['rates'] for g in groups],axis=0)
        if rates.shape!=(5,) or not np.isfinite(rates).all() or (rates<0).any() or rates.sum()<=0:raise ValueError('Invalid historical position prior')
        for c,value in zip(ROLE_COLUMNS,rates):result.at[i,c]=value
        result.at[i,'Role Rate Source']='Position prior ('+'/'.join(groups)+'); '+model['before']
    from datetime import datetime, timezone
    from simmah_nba_individual_learning import frozen_snapshot, apply_individual
    from simmah_nba_learning import apply_learned_roles, MODEL_ROOT
    snapshot=frozen_snapshot(result,datetime.now(timezone.utc).isoformat())
    if snapshot['players']:
        result.attrs['nba_individual_rate_snapshot']=snapshot
        result.attrs['nba_individual_source_rates']={**originals,**{k:v['rates'] for k,v in snapshot['players'].items()}}
    result=apply_individual(result,slate_day,MODEL_ROOT)
    return apply_learned_roles(result,slate_day)



