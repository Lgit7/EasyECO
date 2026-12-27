import json
import unittest
from substitution import compatible, signature, check_exports


class Substitution(unittest.TestCase):
    def setUp(self):
        self.old={"Supplier":"LCSC", "Supplier Part":"C1", "Manufacturer Part":"A",
                  "Value":"10k", "Device":"a", "Footprint":"0603", "Add into BOM":"yes"}
        self.new={**self.old,"Device":"b","Supplier Part":"C2","Manufacturer Part":"B","Value":"4k7"}

    def test_explicit_substitution(self):
        compatible(self.old,self.new,"C1","C2")

    def test_reject_wrong_part_or_scope(self):
        for key,value in [("Device","a"),("Footprint","0805"),("DNP","yes"),
                          ("Supplier Part","C9"),("Add into BOM","no"),("Manufacturer Part","")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                compatible(self.old,{**self.new,key:value},"C1","C2")
        with self.assertRaises(ValueError):
            compatible(self.old,self.new,"C9","C2")

    def test_pin_reversal(self):
        pin=dict(x=10,y=0,partId="p",length=5,rotation=0,yAxisDirection="up",pinShape="NONE")
        pins={"a":pin,"b":dict(pin,x=-10)}
        a=signature((pins,{"a":"1","b":"2"}),"p")
        self.assertNotEqual(a,signature((pins,{"a":"2","b":"1"}),"p"))
        with self.assertRaises(ValueError):
            signature((pins,{"a":"1","b":"1"}),"p")

    def test_stale_pcb_even_with_correct_schematic(self):
        def export(row):
            return json.dumps({"components":{"id":{"props":dict(row,Designator="R1")}}})
        data={"source":export(self.new),"layout":export(self.old)}
        with self.assertRaisesRegex(ValueError,"layout"):
            check_exports(data,"R1",self.new)
        data["layout"]=data["source"]
        check_exports(data,"R1",self.new)
