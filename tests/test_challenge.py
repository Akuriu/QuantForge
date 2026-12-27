"""Small deterministic tests for the micro-account research benchmark."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from research import curve, challenge, ceiling, active, replicate

def snap(n):
    v=n*curve.SOL
    x=1073000000000000*30//n
    return [v,x,v-30*curve.SOL,x-279900000000000,125]


def route(end=65):
    return [[[30+d,snap(40)]]+[[30+d+h,snap(end) if end else None] for h in curve.TERMS]
            for d,_,_ in curve.COSTS]


class CurveTests(unittest.TestCase):
    def test_isolation(self):
        for i,b in enumerate(curve.LIMITS[1:]):
            self.assertEqual(curve.part(b-361),i)
            self.assertIsNone(curve.part(b-360))
            self.assertIsNone(curve.part(b))
        self.assertGreater(replicate.DATES[0],curve.LIMITS[-1])
        self.assertFalse(set(curve.SOURCE["files"]).intersection(replicate.SOURCE2["files"]))

    def test_no_future_inputs(self):
        dtype=[(n,'i8') for n in ('us','user','buy','amount','issuer','vsol','vtok','rsol','rtok','bps')]
        a=np.array([(int(i*curve.M),i,i%2,30000000,0,*snap(40)) for i in range(0,361,1)],dtype=dtype)
        r=curve.record(100,a)
        self.assertIsNotNone(r)
        a['vsol'][30:]=0
        b=curve.record(100,a)
        self.assertEqual(r[:2],b[:2])
        self.assertNotEqual(r[2],b[2])

    def test_reservations_and_locked_positions(self):
        rows=[[i,[],route(None)] for i in range(7)]
        b=challenge.account(rows,[True]*7,30,0,detail=True)
        self.assertEqual((b['blocked'],b['skips'],b['closed']),(3,4,0))
        self.assertEqual(b['cash'],97029900)
        self.assertEqual([x[3] for x in b['log']],[1000000,990000,980100])

    def test_unchanged_quotes_cost_money(self):
        for c in (0,1):
            t,m,s=challenge.execute(route(40),1000000,30,c)
            self.assertLess(m,1000000)
            self.assertEqual(s,'closed')
            self.assertGreater(t,60)
        p=route()
        p[0][0][1]=None
        self.assertEqual(challenge.execute(p,1000000,120,0)[1:],(1000000,'missed'))

    def test_oracle_and_concave_bound(self):
        for c in (0,1):
            for n in (33,40,47,82,109):
                p=route(n)
                for cap in (25000,1000000,10000000000,20*curve.SOL):
                    bound=ceiling.gain_limit(p[c][0][1],p[c][1][1],c,cap)
                    for i in range(1,201):
                        stake=cap*i//200
                        _,v,_=challenge.execute(p,stake,30,c)
                        self.assertLessEqual(v-stake,bound)
            rows=[[i*3,[],route(42+i%50)] for i in range(90)]
            oracle=challenge.upper(rows,c)
            account=challenge.account(rows,[True]*90,30,c)
            tight=ceiling.ceiling(rows,c,100)
            self.assertLessEqual(account['peak'],tight['bound'])
            self.assertLessEqual(tight['bound'],oracle['compounded'])
            self.assertLessEqual(challenge.account(rows,[True]*90,30,c,compound=False)['peak'],oracle['fixed'])

    def test_zero_trades_fail_qualification(self):
        b=challenge.account([],[],30,0)
        self.assertFalse(challenge.qualify([b,b]))
        self.assertFalse(b['hit'])
        self.assertTrue(challenge.qualify([dict(b,closed=12,trimmed=b['initial']+1)]*2))

    def test_secondary_choices_ignore_no_trade(self):
        e=[dict(quality2=x,books=[dict(closed=n,cash=c)]*2) for x,n,c in ((9,0,10),(0,15,8),(-1,6,12))]
        self.assertEqual(active.controls(dict(experiments=e)),dict(volume=1,upside=2))

    def test_replicate_rejects_modified_lock_before_loading(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'frozen.json').write_text('{}')
            with patch.object(replicate,'dataset',side_effect=AssertionError):
                with self.assertRaisesRegex(ValueError,'weights'):
                    replicate.replicate(root/'unused',root,root/'out')
