"""Synthetic graph-based power roles, no real device ratings or board data."""
from pathlib import Path
import argparse, copy, sys, unittest

def fixture():
    nets={"U7":["P_IN","S_X","B_X","F_X","GND"],"L4":["S_X","P_OUT"],"D2":["S_X","GND"],
          "C1":["P_IN","GND"],"C2":["S_X","B_X"],"C3":["P_OUT","GND"],
          "R1":["F_X","P_OUT"],"R2":["F_X","GND"],"U8":["P_SECOND","Q_OUT","GND","Q_OUT"],
          "C5":["P_SECOND","GND"],"C6":["Q_OUT","GND"]}
    parts={r:{"pins":{str(i+1):v for i,v in enumerate(ns)}} for r,ns in nets.items()}
    reference={"circuit":{"U7":[{"attributes":{"Manufacturer Part":"TPS5450"}}],
                          "U8":[{"attributes":{"Manufacturer Part":"1117"}}]}}
    return {"parts":parts,"known":sorted({n for v in nets.values() for n in v}),"ground":["GND"],"reference":reference}

class PowerRoles(unittest.TestCase):
    def test_distinct_rails_and_real_endpoints(self):
        from power_topology import infer
        m=fixture();g=infer(m)
        self.assertEqual(g["status"],"graph_candidates")
        b,l=g["stages"]
        self.assertEqual((b["input_net"],b["switch_net"],b["output_net"],b["feedback_net"]),("P_IN","S_X","P_OUT","F_X"))
        self.assertEqual((l["input_net"],l["output_net"]),("P_SECOND","Q_OUT"))
        self.assertNotEqual(b["output_net"],l["input_net"])
        self.assertTrue(any("separate nets" in x["message"] for x in g["cautions"]))
        for row in g["pairs"]:
            for end in ("from","to"):
                ref,pin=row[end]
                self.assertEqual(m["parts"][ref]["pins"][pin],row["net"])
    def test_anonymous_switch_and_missing_roles(self):
        from power_topology import infer
        m=fixture()
        for p in m["parts"].values():
            p["pins"]={k:("UNKNOWN_NODE" if v=="S_X" else v) for k,v in p["pins"].items()}
        m["known"]=["UNKNOWN_NODE" if x=="S_X" else x for x in m["known"]]
        self.assertEqual(infer(m)["stages"][0]["switch_net"],"UNKNOWN_NODE")
        for component in ("D2","C2","R2"):
            n=copy.deepcopy(m);del n["parts"][component]
            g=infer(n)
            self.assertEqual(g["status"],"ambiguous")
            self.assertFalse(any(s["kind"]=="buck_graph" for s in g["stages"]))

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--app",required=True);v=parser.parse_args()
    sys.path.insert(0,str(Path(v.app).resolve()))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PowerRoles)).wasSuccessful())
