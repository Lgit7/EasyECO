"""Install a self-contained copy from the checked-out sources. Never overwrite skills."""
import argparse
from pathlib import Path
import shutil
import tempfile

from transaction import publish

MODULES = ("layer_bridge","substitution","grid_route","design_flow","design_job","identity","local_design","native_drc", "pcb_review", "agent_review", "bom", "crosscheck", "easyeco", "edit", "native",
           "preflight", "report", "review", "transaction")


def install(parent):
    parent = Path(parent).resolve()
    target = parent/"easyeco"
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"skill already exists: {target}")
    root = Path(__file__).resolve().parent
    parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        folder = Path(tmp)/"easyeco"
        (folder/"agents").mkdir(parents=True)
        (folder/"scripts").mkdir()
        for name in ("SKILL.md","agents/openai.yaml"):
            shutil.copyfile(root/"skills"/"easyeco"/name, folder/name)
        for name in MODULES:
            shutil.copyfile(root/(name+".py"), folder/"scripts"/(name+".py"))
        publish(folder,target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("parent", help="destination skills directory")
    print(install(parser.parse_args().parent))
