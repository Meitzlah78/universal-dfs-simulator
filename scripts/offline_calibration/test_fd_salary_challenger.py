import collections as C
import datetime as dt
import numpy as np
from fd_salary_challenger import indices, BINS, experiment

def test_identity_and_counts():
    salary=[60000,59900,58000,52000,60000,58000,40000,10000]
    groups=[('A',3,1)]*4+[('B',4,2)]*4
    target=np.zeros(len(BINS)-1); target[0]=.8;target[3]=.1;target[-1]=.1
    base,_=indices(salary,groups,target,4,0)
    chal,_=indices(salary,groups,target,4)
    assert sorted(base)==list(range(len(salary)))
    assert C.Counter(groups[i] for i in chal)==C.Counter(groups)
    assert set(chal)<=set(range(len(salary)))
    assert np.array_equal(chal,indices(salary,groups,target,4)[0])

def test_salary_improves_with_prior_support():
    salary=[60000]*100+[50000]*900
    target=np.zeros(len(BINS)-1);target[0]=1
    challenger,missing=indices(salary,[('A',3,0)]*1000,target,1729)
    assert np.mean(np.array(salary)[challenger])>np.mean(salary)
    assert missing==0
    assert np.any(np.array(salary)[challenger]==50000) # no hard floor

def test_missing_support():
    target=np.zeros(len(BINS)-1);target[0]=1
    ix,missing=indices([50000,51000],[('A',3,0)]*2,target,4)
    assert missing==1
    assert sorted(ix)==[0,1]

def test_no_same_date_training():
    d={'lock':dt.datetime(2026,12,17,20,15),'cid':'B'}
    t={'lock':dt.datetime(2026,12,17,12),'cid':'A'}
    try:experiment([t],d,False)
    except ValueError:return
    raise AssertionError("same-date training accepted")

if __name__=='__main__':
    tests=[v for k,v in list(globals().items()) if k.startswith('test_')]
    for test in tests:
        test()
        print('PASS',test.__name__)
    print(f'{len(tests)} passed')
