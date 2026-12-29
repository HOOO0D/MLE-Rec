"""P23.6 offline regressions including manual coding of prior P23.5 claims."""
import json
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import p236 as p


class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p.init()
        cls.cases=p.materials()

    def setUp(self):
        self.fact=p.FACTS["X"][4]
        self.v=p.make_view(self.cases["X"],"C",[4])[1]
        self.f=dict(round=4,ref=2,parent=0,delta=0.000391,direction="UP",promotion="REJECTED")

    def assess(self,f=None,view=None,cited=None,fact=None):
        v=view or self.v
        return p.facts.audit(fact or self.fact,self.fact["batch"],4,v,
                             cited if cited is not None else list(v["action_index"].values()), f or self.f)

    def test_positive_rejected(self):
        self.assertEqual(self.assess()["status"],"VERIFIED")
        self.assertEqual(self.fact["forecast_verdict"],"SUPPORTED")
        self.assertEqual(self.fact["agent_forecast_verdict"],"CONTRADICTED")
        self.assertEqual(self.fact["promotion"],"REJECTED")

    def test_mismatches(self):
        for field,value,code in (("ref",3,"CROSS_ROUND"),("round",5,"WRONG_ROUND"),
                ("parent",1,"WRONG_PARENT"),("direction","DOWN","WRONG_DIRECTION"),
                ("delta",-0.000391,"INTERNAL_SIGN_CONFLICT"),("delta",0.001346,"WRONG_DELTA"),
                ("ref",42,"INVALID_REF"),("promotion","PROMOTED","WRONG_PROMOTION")):
            with self.subTest(field=field):
                a=dict(self.f,**{field:value})
                copy=a.copy()
                self.assertIn(code,self.assess(a)["flags"])
                self.assertEqual(a,copy)

    def test_missing(self):
        v=p.make_view(self.cases["X"],"A",[])[1]
        self.assertIn("NO_TARGET_EVIDENCE",self.assess(view=v)["flags"])
        self.assertIn("UNSUPPORTED",self.assess(cited=[])["flags"])
        f=dict(round=4,ref=None,parent=None,delta=None,direction="UNKNOWN",promotion="UNKNOWN")
        self.assertEqual(self.assess(f,v)["status"],"UNKNOWN")
        self.assertIn("DIRECTION_UNRESOLVED",self.assess(f)["flags"])

    def test_binding(self):
        for field in ("protocol","parent_commit","batch","round","prediction","promotion","delta","pairs"):
            with self.assertRaises(ValueError):
                self.assess(fact=dict(self.fact,**{field:None}))
        with self.assertRaises(ValueError):
            self.assess(fact=p.FACTS["U"][2])
        self.v["action_evidence"][self.v["action_index"]["2"]]["value"]["detail"]["parent"]="LIVE-C_17-0002"
        with self.assertRaises(ValueError):
            self.assess()

    def test_bad_format(self):
        for f in (dict(self.f,ref=True),dict(self.f,round="4"),dict(self.f,delta=float("nan")),
                  dict(self.f,extra=1),dict(self.f,promotion="UP"),{}):
            with self.assertRaises(ValueError):
                p.deepseek.validate_finding(f)

    def test_all_scenarios(self):
        for label,case in self.cases.items():
            n=p.CASES[label][2]
            v=p.make_view(case,"B",[n])[1]
            fact=p.FACTS[label][n]
            f=dict(round=n,parent=fact["parent"],delta=fact["delta"],ref=2,
                   direction=p.facts.direction(fact["delta"]),promotion=fact["promotion"])
            result=p.facts.audit(fact,fact["batch"],n,v,[v["action_index"]["2"]],f)
            self.assertEqual(result["status"],"VERIFIED")

    def test_p235_cases(self):
        # Original claims were prose. Pre-coded examples, never model-generated structured data.
        source=p.ROOT/"docs/p235/results.json"
        self.assertEqual(p.sha(source),"e31c083c72f49aeb0ee47637d0d20e1f68c4eadfb949090ed2382a69c446bb66")
        prior=json.loads(source.read_bytes())["cases"]
        for k in ("YQC","ZQC","YQB","ZQB"):
            self.assertEqual(prior[k]["judgment"],"SUPPORTED")
            self.assertLess(prior[k]["actual_delta"],0)
            label=k[0]
            v=p.make_view(self.cases[label],k[2],[1] if k[2]=="C" else [])[1]
            r=next(int(i) for i,vv in v["action_index"].items() if vv=="EV:previous")
            f=dict(round=1,ref=r,parent=None,delta=0.001346,direction="UP",promotion="UNKNOWN")
            fact=p.FACTS[label][1]
            flags=p.facts.audit(fact,fact["batch"],1,v,list(v["action_index"].values()),f)["flags"]
            self.assertTrue({"CROSS_ROUND","UNSUPPORTED","WRONG_DIRECTION","WRONG_DELTA"}<=set(flags))
        self.assertEqual(prior["XQC"]["judgment"],"UNKNOWN")
        self.assertIn("DIRECTION_UNRESOLVED",self.assess(dict(self.f,direction="UNKNOWN"))["flags"])


if __name__=="__main__":
    unittest.main()
