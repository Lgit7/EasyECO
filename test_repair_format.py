import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demo import fixture
from repair_format import asset_store, encode, repair_file, repair
from transaction import manifest


def diagnostics(*issues):
    return dict(ok=not issues,summary=dict(error=len(issues),warning=0,info=0),problems=list(issues))


def missing(tag,field,line=1):
    return dict(code="SCHEMA_REQUIRED",type=tag,field=field,id="x",severity="error",fileLine=line)


class FormatRepair(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.file=self.root/"page.esch2"

    def test_defaults_and_preservation(self):
        for kind,key,value in [("TEXT","strikeout",False),("PREFERENCE","preferenceConfig",""),
                               ("PRIMITIVE","display",True)]:
            head=dict(type=kind,id="x")
            self.file.write_bytes(encode(head,dict(x=3)))
            repair_file(self.file, diagnostics(missing(kind,key)), {})
            self.assertEqual(self.file.read_bytes(),encode(head,{"x":3,key:value}))

    def test_no_overwrite(self):
        data=encode(dict(type="TEXT",id="x"),dict(strikeout=True))
        self.file.write_bytes(data)
        with self.assertRaises(ValueError):
            repair_file(self.file,diagnostics(missing("TEXT","strikeout")),{})
        self.assertEqual(self.file.read_bytes(),data)

    def test_asset(self):
        content="data:image/png;base64,AA=="
        key=hashlib.sha256(content.encode()).hexdigest()
        source=self.root/"asset.esch2"
        source.write_bytes(encode(dict(type="BLOB",id=key),dict(content=content)))
        page=encode(dict(type="DOCHEAD"),dict(docType="SCH_PAGE",uuid="p"))
        data=encode(dict(type="OBJ",id="x"),dict(content="blob:"+key))+page
        self.file.write_bytes(data)
        info=diagnostics(dict(missing("OBJ","content"),code="REF_DANGLING"))
        for store in ({},{key:"wrong"}):
            with self.assertRaises(ValueError):
                repair_file(self.file,info,store)
            self.assertEqual(self.file.read_bytes(),data)
        repair_file(self.file,info,asset_store([source]))
        self.assertIn(content.encode(),self.file.read_bytes())
        self.assertTrue(self.file.read_bytes().endswith(page))

    def test_canvas(self):
        self.file.write_bytes(encode(dict(type="DOCHEAD"),dict(docType="SCH_PAGE",uuid="p"))
                              +encode(dict(type="META"),{})+encode(dict(type="ATTR"),{}))
        issue=dict(code="COMPANION_MISSING",docType="SCH_PAGE",docUuid="p",
                   severity="warning",message="missing CANVAS")
        info=dict(ok=True,summary=dict(error=0,warning=1,info=0),problems=[issue])
        repair_file(self.file,info,{})
        self.assertIn(b'"originX":0',self.file.read_bytes().splitlines()[2])

    def test_rollback(self):
        index=fixture(self.root/"src",False,False)
        initial=manifest(index.parent)
        with patch("repair_format.scan",side_effect=[diagnostics(),diagnostics(missing("TEXT","strikeout"))]):
            with self.assertRaises(ValueError):
                repair(index,self.root/"output",[])
        self.assertFalse((self.root/"output").exists())
        self.assertEqual(initial,manifest(index.parent))
        self.assertFalse(list(self.root.glob(".repair-*")))
