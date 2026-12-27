"""A separate upper bound for the challenge. Never used as a model input."""
import argparse
import heapq
from math import isqrt
from pathlib import Path
from .curve import COSTS,SOL
from .challenge import dataset
from .data import write_json


def gain_limit(entry,exit_state,cost,cap):
    """Upper bound on a positive integer gain over every debit from 0 to cap."""
    _,slip,fee=COSTS[cost]
    if cap<=fee or not entry or not exit_state:
        return 0
    v,x,_,_,charge=entry
    w,y,_,_,charge2=exit_state
    B=10000
    c=w*x*(B-slip)**2*(B-max(125,charge2))
    d=y*v*(B+max(125,charge))*B**2
    e=(B*y+x*(B-slip))*B**2
    if c<=d:
        return 0
    z=cap-fee
    # Dropping intermediate floors upper-bounds gain by c*z/(d+e*z) - z - 2*fee.
    # Optimize this concave function, keeping all bounds in exact integer arithmetic.
    if c*d>=(d+e*z)**2:
        best=c*z//(d+e*z)-z
    else:
        best=(c+d-2*isqrt(c*d))//e
    return max(0,best-2*fee)


def ceiling(rows,cost,rate):
    initial=cash=10*SOL//rate
    pending=[]
    for t,_,paths in rows:
        while pending and pending[0][0]<=t:
            cash+=heapq.heappop(pending)[1]
        entry=paths[cost][0][1]
        prior=0
        # Credit positive increments only, respecting each possible receipt time.
        for at,exit_state in sorted(paths[cost][1:],key=lambda p:p[0]):
            gain=gain_limit(entry,exit_state,cost,cash//100)
            if gain>prior:
                heapq.heappush(pending,(t+at-30,gain-prior))
                prior=gain
    return dict(initial=initial,bound=cash+sum(g for _,g in pending))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("data",type=Path)
    cli.add_argument("out",type=Path)
    args=cli.parse_args()
    rows=dataset(args.data)[2]
    result={str(rate):[ceiling(rows,c,rate) for c in (0,1)] for rate in (50,100,150)}
    write_json(args.out,result)
    print(result)
