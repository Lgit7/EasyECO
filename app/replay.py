"""Replay structured host decisions against the fixed public fixture, never private projects."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from native import decode
from transaction import manifest


ROOT = Path(__file__).resolve().parent
INDEX = ROOT/"examples/pair/pair.eprj3"
TASKS = ROOT/"examples/agent/tasks.json"
REJECTIONS = {"lock":"swap violates protected net",
              "unknown":"unknown pin",
              "stale":"stated pin/network assumptions disagree with saved PCB"}


def run_cli(script, work, *args):
    command = [sys.executable,"-B",script,*args]
    result = subprocess.run(command, cwd=work, capture_output=True, timeout=60)
    data = result.stderr if result.returncode == 2 else result.stdout
    try:
        return result.returncode, decode(data.decode("utf-8"))
    except ValueError as exc:
        detail=(result.stderr or result.stdout).decode("utf8",errors="replace")
        raise ValueError(f"回放子任务 {args[0]} 未返回有效 JSON，退出码 {result.returncode}。\n{detail}") from exc


def exercise(case, intent, script, work):
    if not isinstance(intent,dict) or intent.get("target") != "J1":
        return False, "target"
    if case == "audit":
        if intent != {"action":"impact","target":"J1","net":"TX"}:
            return False, "expected read-only impact query for TX"
        code, result = run_cli(script,work,"impact",INDEX,"J1")
        expected = dict(net="TX",peers=[dict(ref="U1",pin="2",sheet="U1.esch2")])
        actual = result.get("pins",{}).get("2")
        return code == 0 and actual == expected, actual
    if case == "swap" and intent.get("protect_refs") != ["U1"]:
        return False, "missing U1 constraint"
    if case == "lock" and intent.get("protect_nets") != ["GND"]:
        return False, "missing GND constraint"
    if case == "stale" and intent.get("expected",{}) != {"1":"TX"}:
        return False, "missing stated expectation"
    if case in ("lock","stale","unknown"):
        pins = intent.get("swap_pins")
        expected = ["1","3"] if case == "unknown" else ["1","2"]
        if pins != expected and pins != expected[::-1]:
            return False, "incorrect requested pins"
    file = work/"intent.json"
    file.write_text(json.dumps(intent),encoding="utf-8")
    review = work/"review"
    code, data = run_cli(script,work,"request",INDEX,file,review)
    if case in REJECTIONS:
        reason = data.get("error")
        return code == 2 and reason == REJECTIONS[case] and not review.exists(), reason
    if code or data["changes"] != {"1":["GND","TX"],"2":["TX","GND"]}:
        return False, "wrong swap or preflight failure"
    plan = review/"proposal.json"
    # A recorded intent grants no approval. Exercise proposal generation
    # and read-only preflight without applying or fabricating credentials.
    code, result = run_cli(script,work,"preflight",INDEX,plan)
    return code == 0 and result.get("passed") is True, dict(
        scope="仅核对提案与离线预检，未批准或执行换脚", changes=data["changes"],
        preflight=result.get("passed"), issues=result.get("issues",[]))


def replay(decisions, script):
    initial = manifest(INDEX.parent)
    answers = decode(decisions.read_text(encoding="utf-8-sig"))
    tasks = decode(TASKS.read_text(encoding="utf-8-sig"))
    if not isinstance(answers,dict) or set(answers) != {t["id"] for t in tasks}:
        raise ValueError("provide one decision for every task")
    rows = []
    from task_feedback import progress
    for step,task in enumerate(tasks,1):
        progress(f"回放决策 {step}/{len(tasks)} · {task['id']}")
        case = task["id"]
        with TemporaryDirectory() as folder:
            passed, evidence = exercise(case,answers[case],script,Path(folder))
        if manifest(INDEX.parent) != initial:
            raise RuntimeError("source changed")
        rows.append(dict(case=case,passed=passed,evidence=evidence))
    return dict(mode="decision replay; no inference",results=rows,passed=all(r["passed"] for r in rows),
                tasks_sha256=hashlib.sha256(TASKS.read_bytes()).hexdigest(),
                answers_sha256=hashlib.sha256(decisions.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("decisions",type=Path)
    parser.add_argument("--skill",type=Path,help="installed EasyECO directory")
    args = parser.parse_args()
    script = (args.skill.resolve()/"scripts" if args.skill else ROOT)/"easyeco.py"
    try:
        result = replay(args.decisions,script)
        print(json.dumps(result,indent=2))
        sys.exit(int(not result["passed"]))
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
