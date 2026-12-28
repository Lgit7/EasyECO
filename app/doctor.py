import json
import shutil
import subprocess
import sys


def probe(*args):
    exe = shutil.which("lceda-pro")
    if not exe:
        raise RuntimeError("lceda-pro missing from PATH")
    result = subprocess.run([exe, *args], capture_output=True, timeout=30, check=True)
    data = json.loads(result.stdout)
    if not data["ok"]:
        raise RuntimeError(data.get("error"))
    return data["value"]


if __name__ == "__main__":
    try:
        bridge = probe("doctor")
        mode = probe("mode", "query")
        print(json.dumps(dict(bridge=bridge, mode=mode)))
        sys.exit(0 if all(bridge.get(k) is True for k in
                          ("connected", "versionMatch", "resultChannel")) else 1)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
