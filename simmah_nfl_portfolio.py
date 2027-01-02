"""NFL selector UI boundary: cache, explicit status and recoverable assignments."""
import hashlib,json,logging
import numpy as np
import pandas as pd
from simmah_selector_budget import select_quality_budget,VERSION

LOG=logging.getLogger(__name__)

# Only these fields affect selection. Displayed exposure/ownership summaries
# change after assignment and must not invalidate an otherwise identical solve.
CONSTRAINT_FIELDS = ('Lock', 'Fade', 'Min Exposure %', 'Max Exposure %',
    'Captain Min %', 'Captain Max %', 'MVP Min %', 'MVP Max %',
    'Flex Min %', 'Flex Max %')


def selection_key(state,site,mode):
    contest=state.get('selected_dk_contest' if site=='DraftKings' else 'selected_fd_contest') or {}
    return 'nfl_selector_'+site+'_'+mode+'_'+str(contest.get('id') or 'unassigned')


def preserve_existing(state):
    """Called after restoring the slate, before any build invalidation."""
    for site,mode,source in [('DraftKings','Showdown','portfolio_df'),
            ('DraftKings','Classic','classic_contest_entries_df'),
            ('FanDuel','Single Game','fd_assigned_display_single_game'),
            ('FanDuel','Full Roster','fd_full_roster_assigned_portfolio')]:
        value=state.get(source)
        if isinstance(value,pd.DataFrame) and not value.empty:
            state[selection_key(state,site,mode)+'_recovery']=value.copy(deep=True)


BALANCED_METRIC = 'BalancedScore'


def rank_balanced(candidates, slots):
    """Rank the full scored candidate pool, using the frozen SE backtest formula."""
    if candidates.empty or not {'Top1', 'CashRate'} <= set(candidates):
        raise ValueError('Balanced requires a completed contest SIM with cash and Top 1% rates.')
    rates = candidates[['Top1', 'CashRate']].apply(pd.to_numeric, errors='coerce')
    if not np.isfinite(rates.to_numpy()).all() or not ((rates >= 0) & (rates <= 1)).all().all():
        raise ValueError('Balanced requires valid simulated finish probabilities.')
    ranked = candidates.copy()
    # Do not average the raw probabilities: their scales are very different.
    ranked[BALANCED_METRIC] = rates.rank(method='average', pct=True).mean(axis=1)
    ranked['_balanced_roi'] = pd.to_numeric(
        ranked.get('Expected ROI (%)', pd.Series(np.nan, index=ranked.index)), errors='coerce')
    ranked['_balanced_roster'] = [
        (str(row[0]), *sorted(map(str, row[1:])))
        for row in ranked[slots].itertuples(index=False, name=None)]
    return ranked.sort_values(
        [BALANCED_METRIC, '_balanced_roi', '_balanced_roster'],
        ascending=[False, False, True], kind='stable', na_position='last'
    ).drop(columns=['_balanced_roi', '_balanced_roster']).reset_index(drop=True)


def _select_single_entry(ranked, slots, controls, quality_metric):
    """An SE has no concentration objective; honor all explicit role/overall limits."""
    from simmah_exposure_limits import validate_exposure_limits
    from math import ceil, floor
    special = next((s for s in slots if s in ('Captain', 'MVP')), None)
    if ranked[slots].isna().any().any() or any(len(set(r)) != len(slots) for r in ranked[slots].to_numpy()):
        raise ValueError('Missing or repeated roster player')
    required, banned = {}, {}
    roles = ['Overall'] + ([special, 'Flex'] if special else [])
    for role in roles:
        required[role], banned[role] = set(), set()
        for name, cfg in controls.items():
            def pct(key, default):
                v = float(cfg.get(key, default))
                if not np.isfinite(v) or not 0 <= v <= 100:
                    raise ValueError('Invalid exposure percent: ' + key)
                return v
            if role == 'Overall':
                lo = 100. if cfg.get('Lock', False) else pct('Min Exposure %', 0.)
                hi = 0. if cfg.get('Fade', False) else pct('Max Exposure %', 100.)
            else:
                lo, hi = pct(role + ' Min %', 0.), pct(role + ' Max %', 100.)
            low, high = ceil(lo / 100 - 1e-9), floor(hi / 100 + 1e-9)
            if low > high:
                raise ValueError(f'{name}: {role} minimum exceeds capped maximum; no limits relaxed')
            if low:
                required[role].add(name)
            if not high:
                banned[role].add(name)
    for i, row in enumerate(ranked[slots].itertuples(index=False, name=None)):
        picks = {'Overall': set(row)}
        if special:
            captain = row[slots.index(special)]
            picks.update({special: {captain}, 'Flex': set(row) - {captain}})
        if all(required[role] <= picks[role] and not banned[role] & picks[role] for role in roles):
            result = ranked.iloc[[i]].copy().reset_index(drop=True)
            validate_exposure_limits(result, slots, controls)
            score = float(result[quality_metric].iloc[0])
            result.attrs.update(quality_optimum=score, selected_quality=score,
                quality_loss_budget=0., actual_quality_loss=0., automatic_cap_pct=100.,
                effective_automatic_cap_pct=100., max_exposure_pct=100.,
                diversity_optimal=True, diversity_requested=False)
            return result
    raise ValueError('No single lineup satisfies the manual limits; no limits relaxed. For one entry, any selected player needs a 100% maximum in the applicable role. Check locks, fades and minimums.')


def render_status(st,portfolio):
    a=portfolio.attrs
    if a.get('portfolio_selection')!=VERSION:return
    if a.get('single_entry'):
        objective = 'Balanced score' if a.get('quality_metric') == BALANCED_METRIC else 'Top 1%'
        st.caption(f"Single entry: highest feasible {objective}; no automatic diversity cap. Manual limits stay enforced.")
    else:
        objective = 'Balanced score' if a.get('quality_metric') == BALANCED_METRIC else 'Top 1%'
        st.caption(f"Portfolio quality budget: at least 95% of the best feasible {objective} total. "
            f"Quality loss: {100*a['actual_quality_loss']:.2f}%. "
            f"Hard automatic cap: {a['automatic_cap_pct']:g}%. Manual limits stay enforced.")
    if not a.get('diversity_optimal',False):
        st.warning('Diversity search timed out. This portfolio passed the count, quality-budget and exposure checks; minimum concentration was not certified. Using this validated portfolio for assignment and export.')


def select_for_app(st,candidates,slots,count,*,controls,diversity,site,mode,previous=None,quality_metric='Top1'):
    """Return a validated new portfolio or None; caller must stop on None.

    Existing assigned tables are never written here. Recovery copies survive
    invalidation. A validated diversity-timeout portfolio follows the same
    assignment/export path as a completed solve; hard validation failures stop.
    """
    state=st.session_state;key=selection_key(state,site,mode)
    if isinstance(previous,pd.DataFrame) and not previous.empty:
        state[key+'_recovery']=previous.copy(deep=True)
    old=state.get(key+'_recovery')
    try:
        if 'Top1' not in candidates:
            raise ValueError('Run CONTEST SIM to obtain Top 1% estimates before selecting an NFL portfolio.')
        controls={name:{field:cfg[field] for field in CONSTRAINT_FIELDS if field in cfg}
                  for name,cfg in (controls or {}).items()}
        # Table sorting is not a selection input. Canonical roster order also
        # makes the cache independent of the user's display ranking choice.
        single_entry = int(count) == 1
        settings=dict(version=VERSION,count=int(count),controls=controls,diversity=float(diversity))
        if single_entry:
            # In one entry all selected players necessarily have 100% exposure.
            # The automatic multi-entry cap must not make selection infeasible.
            settings.update(diversity=None, single_entry_version=1)
        if quality_metric == BALANCED_METRIC:
            candidates=rank_balanced(candidates, slots)
            settings.update(quality_metric=BALANCED_METRIC, balanced_version=1)
            signature_columns=slots+[BALANCED_METRIC]
        elif quality_metric == 'Top1':
            candidates=candidates.sort_values(slots,kind='stable').reset_index(drop=True)
            if single_entry:
                rates=pd.to_numeric(candidates['Top1'],errors='coerce')
                if not np.isfinite(rates).all() or not ((rates >= 0) & (rates <= 1)).all():
                    raise ValueError('Single entry requires valid Top 1% probabilities.')
                candidates=candidates.assign(Top1=rates).sort_values('Top1',ascending=False,kind='stable').reset_index(drop=True)
            signature_columns=slots+['Top1']
        else:
            raise ValueError('Unsupported NFL portfolio objective')
        sig=hashlib.sha256(pd.util.hash_pandas_object(candidates[signature_columns],index=False).values.tobytes()+
            json.dumps(settings,sort_keys=True,default=str).encode()).hexdigest()
        cached=state.get(key+'_cache')
        if isinstance(cached,dict) and cached.get('signature')==sig:
            portfolio=candidates.iloc[cached['rows']].copy().reset_index(drop=True);portfolio.attrs.update(cached['attrs'])
        else:
            prepared=candidates.copy();prepared['_nfl_selector_row']=np.arange(len(prepared))
            if single_entry:
                portfolio=_select_single_entry(prepared,slots,controls,quality_metric)
                portfolio.attrs.update(single_entry=True,quality_metric=quality_metric)
            elif quality_metric == BALANCED_METRIC:
                portfolio=select_quality_budget(prepared,slots,int(count),controls=controls,
                    automatic_max=100-.4*float(diversity),quality_metric=BALANCED_METRIC)
                portfolio.attrs['quality_metric']=BALANCED_METRIC
            else:
                portfolio=select_quality_budget(prepared,slots,int(count),controls=controls,
                    automatic_max=100-.4*float(diversity))
            rows=portfolio.pop('_nfl_selector_row').astype(int).tolist()
            portfolio.attrs['portfolio_selection']=VERSION
            portfolio.attrs['research_only']=False
            state[key+'_cache']=dict(signature=sig,rows=rows,attrs=dict(portfolio.attrs))
        timed_out=not portfolio.attrs.get('diversity_optimal',False)
        state[key+'_status']=dict(status='validated diversity timeout' if timed_out else 'completed',**portfolio.attrs)
        render_status(st,portfolio)
        if timed_out:
            LOG.warning('NFL selector timeout: %s',json.dumps(dict(key=key,**portfolio.attrs),default=str))
            if isinstance(old,pd.DataFrame) and not old.empty and state.get(key+'_accepted_timeout')!=sig:
                state[key+'_previous']=old.copy(deep=True)
            state[key+'_accepted_timeout']=sig
        LOG.info('NFL selector completed: %s',json.dumps(dict(key=key,**portfolio.attrs),default=str))
        return portfolio
    except Exception as exc:
        state[key+'_status']=dict(status='failed; saved lineups preserved',error=str(exc))
        LOG.warning('NFL selector stopped (%s): %s',key,exc)
        st.error('NFL portfolio selection stopped: '+str(exc))
        if isinstance(old,pd.DataFrame) and not old.empty:
            st.info('Previously saved lineups are preserved below. They may be stale for the current inputs; no new assignments were saved.')
            with st.expander('Previously saved lineups',expanded=False):st.dataframe(old,use_container_width=True,hide_index=True)
        return None
