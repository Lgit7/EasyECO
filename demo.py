"""Build isolated test copies. Never writes into a source EDA project."""
from pathlib import Path
import shutil


def fixture(destination, pcb=True, schematic=True):
    path = Path(destination)
    shutil.copytree(Path(__file__).parent / "examples/pair", path)
    if pcb:
        file = path / "pcb/board.epcb2"
        j1, rest = file.read_text().split('"type": "COMPONENT"', 1)
        j1 = j1.replace('"GND"', '"TEMP"').replace('"TX"', '"GND"').replace('"TEMP"', '"TX"')
        file.write_text(j1 + '"type": "COMPONENT"' + rest)
    if schematic:
        file = path / "sch/main/J1.esch2"
        text = file.read_text().replace('"GND"', '"TEMP"').replace('"TX"', '"GND"').replace('"TEMP"', '"TX"')
        file.write_text(text)
    return path / "pair.eprj3"


if __name__ == "__main__":
    import tempfile
    import json
    from easyeco import plan, verify
    from native import read

    source = Path(__file__).parent / "examples/pair/pair.eprj3"
    proposal = plan(read(source), "J1", {"1":"2","2":"1"})
    with tempfile.TemporaryDirectory() as tmp:
        for case, pcb, sch in [("both",True,True),("pcb_only",True,False),
                               ("sch_only",False,True),("unchanged",False,False)]:
            candidate = fixture(Path(tmp)/case, pcb, sch)
            print(json.dumps(dict(case=case, report=verify(source,candidate,proposal))))
