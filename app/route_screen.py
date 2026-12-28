"""Screen each two-pad net independently on scratch copies; no native checks."""
import argparse
import json
from pathlib import Path
from output_paths import allowed_destination
import shutil
import tempfile

from edit import Document
from local_design import bounds, edit_board
from native import read
from pcb_review import inspect_project
from transaction import binding


def screen(index, width, clearance):
    index, files, board, _ = inspect_project(index)
    from edit import geometry
    from task_feedback import restrictions, progress
    doc = Document(board, "PCB")
    parts = read(board)["parts"]
    issues = restrictions(parts, sorted({t for _,t,i,o in doc.rows if o and geometry(t,o)}))
    if issues:
        return dict(status="unsupported", issues=issues, native_checked=False)
    groups = bounds(doc, parts)
    total = sum(bool(n and n!="NC" and len(p)==2) for n,p in groups.items())
    candidates, blocked = {}, []
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / board.name
        if not allowed_destination(index.parent,scratch):
            raise ValueError("temporary directory must be outside project")
        for net, pads in sorted(groups.items()):
            if not net or net == "NC" or len(pads) != 2:
                continue
            step = len(candidates)+len(blocked)+1
            if step==1 or step%10==0 or step==total:
                progress(f"双焊盘网络筛查 {step}/{total} · {net}")
            shutil.copyfile(board, scratch)
            try:
                result = edit_board(scratch, "route", [net], width, clearance)
            except ValueError as exc:
                if not str(exc).startswith("no clear bounded path:"):
                    raise
                blocked.append(net)
            else:
                candidates[net] = result["length_mil"][net]
    if files != binding(index):
        raise ValueError("source changed during screening")
    return dict(board_sha256=files[board.relative_to(index.parent).as_posix()],
                width_mil=width, clearance_mil=clearance, independent=True,
                native_checked=False, count=len(candidates), blocked=blocked,
                candidate_lengths_mil=candidates)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index")
    parser.add_argument("--width", type=float, default=6)
    parser.add_argument("--clearance", type=float, default=6)
    args = parser.parse_args()
    print(json.dumps(screen(args.index, args.width, args.clearance), indent=2))
