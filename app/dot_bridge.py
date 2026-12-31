"""Explicit, offline file handoff to the user's existing personal Dot.

No network requests, credentials, automatic dispatch, commands or approval tokens.
The desktop generates each request, the user sends its path to their Dot, and
the desktop validates a returned JSON proposal before any local geometry edit.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import uuid

PROTOCOL = "easyeco-dot-task-v1"
DEFAULT_ROOT = Path.home() / "Documents" / "EasyECO-Tasks"
STAGES = {"plan": "布局/布线规划", "review": "独立方案复核", "audit": "布线结果复核"}
MAX_REQUEST = 12 * 1024 * 1024
MAX_RESPONSE = 4 * 1024 * 1024
TTL = dt.timedelta(hours=48)
LEGACY = {".eprj2", ".eprj", ".epro2", ".epro"}
MARKER = ".easyeco-dot-root.json"
HEX = re.compile(r"[0-9a-f]{32}")
FORBIDDEN_APPROVAL_KEYS = {"signature", "geometry", "approved_ai", "approval", "published", "release_ready"}


class DotBridgeError(ValueError):
    """Local handoff validation failure, not a signal to retry another agent."""


class DotPending(DotBridgeError):
    def __init__(self, request_path, response_path, command, stage):
        self.request_path = str(request_path)
        self.response_path = str(response_path)
        self.command = command
        self.stage = stage
        super().__init__(
            f"Dot 协作等待 {STAGES[stage]}。本地任务已导出；未自动调用 Dot、未请求外部 API。\n"
            f"请求：{self.request_path}\n回执：{self.response_path}\n"
            "请把下面指令发送给当前 Dot，收到回执后在 EasyECO 重新预览；不需要修改原工程。\n"
            + command
        )

    def to_dict(self):
        return {
            "dot_pending": True,
            "stage": self.stage,
            "request_path": self.request_path,
            "response_path": self.response_path,
            "command": self.command,
            "error": str(self),
        }


def _json_bytes(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise DotBridgeError("Dot 任务含无法表示为 JSON 的字段。") from exc


def _digest(value):
    return hashlib.sha256(_json_bytes(value)).hexdigest()


def _normal(value):
    """Normalize tuples and JSON numbers before comparing a disk round trip."""
    return json.loads(_json_bytes(value))


def _pairs(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise DotBridgeError("Dot JSON 含重复字段：" + str(key)[:60])
        data[key] = value
    return data


def _no_constant(value):
    raise DotBridgeError("Dot JSON 含非有限数字。")


def _plain(path, directory=True):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise DotBridgeError("Dot 任务目录或文件不能为链接/重解析点：" + str(path))
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise DotBridgeError("Dot 任务路径类型错误：" + str(path))
    # Files with multiple hard links are unsafe to trust as handoff artifacts.
    if not directory and info.st_nlink != 1:
        raise DotBridgeError("Dot 任务文件存在硬链接：" + str(path))
    return info


def _read(path, limit):
    info = _plain(path, False)
    if info.st_size > limit:
        raise DotBridgeError("Dot 任务文件超过大小限制：" + str(path))
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) != info.st_size or len(raw) > limit:
        raise DotBridgeError("Dot 任务文件正在变化，请完成保存再重试。")
    after = _plain(path, False)
    if (after.st_size, after.st_mtime_ns, after.st_ino) != (info.st_size, info.st_mtime_ns, info.st_ino):
        raise DotBridgeError("Dot 任务文件正在变化，请完成保存再重试。")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_pairs, parse_constant=_no_constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise DotBridgeError("Dot 回执/任务不是完整、有效的 JSON：" + str(path)) from exc


def _mkdir_no_links(path):
    # Check lexical ancestors before resolving to ensure an existing junction
    # cannot redirect creation outside the intended local task tree.
    if not path.is_absolute() or ".." in path.parts:
        raise DotBridgeError("Dot 目录必须是完整的本机路径。")
    if str(path).startswith(("\\\\", "//")):
        raise DotBridgeError("Dot 目录不能是网络共享。")
    for parent in list(reversed(path.parents)) + [path]:
        if not os.path.lexists(parent):
            try:
                parent.mkdir()
            except FileExistsError:
                pass
        _plain(parent)
    return path.resolve(strict=True)


def _write_new(path, value, limit):
    raw = _json_bytes(value)
    if len(raw) > limit:
        raise DotBridgeError("Dot 请求超过大小限制。")
    # This directory is exclusively created for the new job.
    with path.open("xb") as stream:
        stream.write(raw)


def _root(config, project):
    target = Path(config.get("dot_dir") or DEFAULT_ROOT).expanduser()
    if not target.is_absolute() or ".." in target.parts:
        raise DotBridgeError("Dot 任务目录必须是本机绝对路径。")
    # Never write handoff files into the selected design tree.
    if target.resolve().is_relative_to(project.parent):
        raise DotBridgeError("Dot 任务目录不能在 PCB 原工程目录内。")
    root = _mkdir_no_links(target)
    marker = root / MARKER
    expected = {"protocol": PROTOCOL, "root": os.path.normcase(str(root))}
    if not os.path.lexists(marker):
        if any(root.iterdir()):
            raise DotBridgeError("Dot 任务目录已有其他文件，请使用空目录。")
        try:
            _write_new(marker, expected, 16384)
        except FileExistsError:
            pass
    if _json_bytes(_read(marker, 16384)) != _json_bytes(expected):
        raise DotBridgeError("Dot 任务目录标记不匹配，请重新选择目录。")
    return root


def _source(config, project):
    """Hash the current saved native project and the explicit original archive.

    For converted working copies the GUI provides dot_source from its trusted
    selected source. Verify the conversion proof against that provided source,
    never read or dereference an arbitrary source path embedded in a project.
    """
    from transaction import binding
    index = Path(project).resolve(strict=True)
    if index.suffix.lower() != ".eprj3" or not index.is_file():
        raise DotBridgeError("Dot 任务需要已保存的原生 PCB 工程入口。")
    _plain(index, False)
    files = binding(index)
    if not files or index.name not in files:
        raise DotBridgeError("Dot 原工程绑定失败。")
    origin = Path(config.get("dot_source") or index).resolve(strict=True)
    _plain(origin, False)
    if origin == index:
        original_sha = _digest(files)
        # A converted load directory with a provenance marker must never be
        # silently treated as the current original, even when caller forgot it.
        if (index.parent.parent.name.startswith("load-")
                and (index.parent.parent / "conversion-cache-evidence.json").exists()):
            raise DotBridgeError("旧版转换工程缺少实际原始文件位置，请重新打开原始文件。")
    elif origin.suffix.lower() in LEGACY:
        from project_input import no_sidecars, sha
        from conversion_cache import tree
        proof_path = index.parent.parent / "conversion-cache-evidence.json"
        if not index.parent.parent.name.startswith("load-") or not proof_path.exists():
            raise DotBridgeError("旧版工程缺少可信转换记录，请重新打开原始工程。")
        proof = _read(proof_path, 8 * 1024 * 1024)
        def norm(v):
            return os.path.normcase(os.path.normpath(v)) if isinstance(v, str) else ""
        if origin.suffix.lower() in {".eprj2", ".eprj"}:
            no_sidecars(origin)
        original_sha = sha(origin)
        if (not isinstance(proof, dict) or proof.get("independent_work_copy") is not True
                or proof.get("source_unchanged") is not True
                or norm(proof.get("source")) != norm(str(origin))
                or norm(proof.get("native_index")) != norm(str(index))
                or proof.get("source_sha256") != original_sha
                or proof.get("files") != tree(index.parent)):
            raise DotBridgeError("旧版原始文件或转换副本已变化，请重新打开原始工程后再预览。")
    else:
        raise DotBridgeError("Dot 原始输入与当前工程不一致，请重新打开工程。")
    # Reopening the unchanged archive may create a new independent working path.
    # Bind to the actual source and saved design bytes, not that disposable path.
    return index, {"path": str(origin), "source_sha256": original_sha,
                   "native_binding_sha256": _digest(files)}


def _validate(v, schema, path="$", depth=0):
    """Small, fail-closed validator for the application's fixed output schemas."""
    if depth > 48:
        raise DotBridgeError("Dot 回执嵌套过深：" + path)
    if schema is True:
        return
    if schema is False or not isinstance(schema, dict):
        raise DotBridgeError("Dot 回执不符合 schema：" + path)
    supported = {
        "$schema", "$id", "title", "description", "type", "properties", "required",
        "additionalProperties", "items", "prefixItems", "minItems", "maxItems",
        "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum",
        "exclusiveMaximum", "enum", "const", "anyOf", "oneOf", "allOf",
        "pattern", "minProperties", "maxProperties", "uniqueItems"
    }
    unknown = set(schema) - supported
    if unknown:
        raise DotBridgeError("Dot 本地 schema 不支持字段：" + ", ".join(sorted(unknown)))
    def reject():
        raise DotBridgeError("Dot 回执不符合 schema：" + path)
    st = schema.get("type")
    tests = {
        "object": lambda: isinstance(v, dict),
        "array": lambda: isinstance(v, list),
        "string": lambda: isinstance(v, str),
        "integer": lambda: type(v) is int,
        "number": lambda: type(v) in (int, float) and (type(v) is int or math.isfinite(v)),
        "boolean": lambda: type(v) is bool,
        "null": lambda: v is None,
    }
    if st is not None:
        ts = [st] if isinstance(st, str) else st
        if not isinstance(ts, list) or not any(x in tests and tests[x]() for x in ts):
            reject()
    if "const" in schema and _json_bytes(v) != _json_bytes(schema["const"]):
        reject()
    if "enum" in schema and not any(_json_bytes(v) == _json_bytes(x) for x in schema["enum"]):
        reject()
    for key in ("anyOf", "oneOf", "allOf"):
        if key not in schema:
            continue
        count = 0
        for sub in schema[key]:
            try:
                _validate(v, sub, path, depth + 1)
            except DotBridgeError:
                continue
            count += 1
        if (key == "anyOf" and count == 0 or key == "oneOf" and count != 1
                or key == "allOf" and count != len(schema[key])):
            reject()
    if isinstance(v, dict):
        if not schema.get("minProperties", 0) <= len(v) <= schema.get("maxProperties", 100000):
            reject()
        props = schema.get("properties", {})
        if not set(schema.get("required", ())) <= set(v):
            reject()
        for k, x in v.items():
            child = props.get(k, schema.get("additionalProperties", True))
            _validate(x, child, path + "." + k[:100], depth + 1)
    elif isinstance(v, list):
        if not schema.get("minItems", 0) <= len(v) <= schema.get("maxItems", 100000):
            reject()
        if schema.get("uniqueItems") and len({_json_bytes(x) for x in v}) != len(v):
            reject()
        prefix = schema.get("prefixItems", [])
        items = schema.get("items", True)
        # Support the fixed tuple schema syntax as well as draft 2020-12 prefixItems.
        if isinstance(items, list):
            prefix, items = items, False
        for i, x in enumerate(v):
            _validate(x, prefix[i] if i < len(prefix) else items,
                      path + "[" + str(i) + "]", depth + 1)
    elif isinstance(v, str):
        if not schema.get("minLength", 0) <= len(v) <= schema.get("maxLength", MAX_RESPONSE):
            reject()
        if "pattern" in schema and re.search(schema["pattern"], v) is None:
            reject()
    elif type(v) in (int, float):
        if ("minimum" in schema and v < schema["minimum"]
                or "maximum" in schema and v > schema["maximum"]
                or "exclusiveMinimum" in schema and v <= schema["exclusiveMinimum"]
                or "exclusiveMaximum" in schema and v >= schema["exclusiveMaximum"]):
            reject()


def _timestamp():
    return dt.datetime.now(dt.timezone.utc)


def _command(request_path, response_path, stage):
    return (
        f"请使用当前 Dot 调用子智能体处理 EasyECO 的{STAGES[stage]}任务。"
        f"读取 已连接电脑上的任务文件：{request_path}。"
        "按其 PCB Skill、数据及 result_schema 评估，只返回结构化方案，不修改原工程、"
        "不调用无关服务，也不要生成批准/签名/验收通过的假证据。"
        "把完整 response_template 的元数据原样保留，用真实 result 替换其中的空对象，"
        f"以 UTF-8 JSON 新文件保存到：{response_path}，完成保存后告诉我。"
    )


def _template(job_id, identity, input_sha, request_sha):
    template = {"protocol": PROTOCOL, "job_id": job_id, "stage": identity["stage"],
                "input_sha256": input_sha, "request_sha256": request_sha, "result": {}}
    # V1 standalone handoffs keep the exact original contract. The V2 flow
    # identity is generated by the locally authorized Flow, never by Dot.
    if "workflow" in identity:
        template["workflow"] = identity["workflow"]
    return template


def _new_job(group, identity, input_sha):
    # Job identifiers are unguessable and paths derive only from our IDs.
    job_id = uuid.uuid4().hex
    pending = group / (".new-" + job_id)
    pending.mkdir()
    now = _timestamp()
    body = {"protocol": PROTOCOL, "job_id": job_id, "created_utc": now.isoformat(),
            "expires_utc": (now + TTL).isoformat(), "input_sha256": input_sha, **identity}
    request_sha = _digest(body)
    request = {**body, "request_sha256": request_sha,
               "response_template": _template(job_id, identity, input_sha, request_sha)}
    _write_new(pending / "request.json", request, MAX_REQUEST)
    job = group / job_id
    pending.rename(job)
    return job, request


def _job(group, identity, input_sha, expected_request=None):
    active = []
    for p in group.iterdir():
        if HEX.fullmatch(p.name):
            _plain(p)
            req = _read(p / "request.json", MAX_REQUEST)
            if not isinstance(req, dict):
                raise DotBridgeError("Dot 请求记录损坏，不能继续。")
            try:
                expiry = dt.datetime.fromisoformat(req["expires_utc"])
                created = dt.datetime.fromisoformat(req["created_utc"])
                if expiry.tzinfo is None or created.tzinfo is None:
                    raise ValueError()
            except (KeyError, TypeError, ValueError) as exc:
                raise DotBridgeError("Dot 请求时间戳无效。") from exc
            now = _timestamp()
            if expiry != created + TTL or created > now + dt.timedelta(minutes=2):
                raise DotBridgeError("Dot 请求已篡改或时间无效。")
            body = {"protocol": PROTOCOL, "job_id": p.name, "created_utc": req["created_utc"],
                    "expires_utc": req["expires_utc"], "input_sha256": input_sha, **identity}
            request_sha = _digest(body)
            expected = {**body, "request_sha256": request_sha,
                        "response_template": _template(p.name, identity, input_sha, request_sha)}
            if _json_bytes(req) != _json_bytes(expected):
                raise DotBridgeError("Dot 请求内容已改变，禁止使用旧回执。")
            if expiry > now:
                active.append((created, p, req))
    if not active:
        if expected_request is not None:
            raise DotBridgeError("本次等待的 Dot 请求已过期或失效，请重新确认预览。")
        return _new_job(group, identity, input_sha)
    # Concurrent creations may leave two immutable requests; newest is the only
    # active one. An old response cannot replace the newest job's response.
    _, p, req = max(active, key=lambda row: (row[0], row[1].name))
    if expected_request is not None and p/"request.json"!=Path(expected_request):
        raise DotBridgeError("当前等待的 Dot 请求已被更新，停止本次预览。")
    return p, req


def structured(config, system, payload, *, stage, project=None, schema=None, prepare_only=False, expected_request=None, workflow=None):
    """Export or resume a single stage. Caller must still verify engineering data.

    Rerun the *same* stage to reuse an unchanged reply. A changed source,
    requirements, skill prompt, stage or output schema generates a distinct
    task. No response is ever approved, executed or written by this bridge.
    """
    if stage not in STAGES or project is None or not isinstance(schema, dict):
        raise DotBridgeError("Dot 任务阶段、工程位置或固定输出 schema 缺失。")
    if not isinstance(system, str) or not isinstance(payload, dict):
        raise DotBridgeError("Dot 任务参数无效。")
    try:
        index, source = _source(config, project)
        identity = _normal({"stage": stage, "source": source, "skill_instructions": system,
                            "payload": payload, "result_schema": schema})
        if workflow is not None:
            if (not config.get("dot_wait") or not isinstance(workflow, dict)
                    or workflow.get("stage") != stage):
                raise DotBridgeError("Invalid locally authorized workflow binding")
            identity["workflow"] = _normal(workflow)
        input_sha = _digest(identity)
        root = _root(config, index)
        if expected_request is not None:
            expected_request=Path(expected_request)
            group=root/input_sha
            if expected_request.parent.parent!=group or expected_request.name!="request.json":
                raise DotBridgeError("当前等待的请求与工程、技能或任务参数不再一致。")
            _plain(group)
        else:
            group = _mkdir_no_links(root / input_sha)
        job, req = _job(group, identity, input_sha, expected_request=expected_request)
        response_path = job / "response.json"
        if prepare_only or not os.path.lexists(response_path):
            raise DotPending(job / "request.json", response_path,
                             _command(job / "request.json", response_path, stage), stage)
        response = _read(response_path, MAX_RESPONSE)
        template = req["response_template"]
        if not isinstance(response, dict) or set(response) != set(template):
            raise DotBridgeError("Dot 回执缺少任务标识或含多余字段；请按 response_template 返回。")
        if any(_json_bytes(response[k]) != _json_bytes(v) for k, v in template.items() if k != "result"):
            raise DotBridgeError("Dot 回执任务、阶段或输入摘要不匹配；不能使用这份旧回执。")
        result = response["result"]
        if not isinstance(result, dict) or FORBIDDEN_APPROVAL_KEYS.intersection(result):
            raise DotBridgeError("Dot 回执必须是方案数据，不允许包含审批、签名或发布结果。")
        _validate(result, schema)
        _, final_source = _source(config, project)
        if _json_bytes(final_source) != _json_bytes(source):
            raise DotBridgeError("原始工程在读取 Dot 回执时发生变化，请重新打开并预览。")
        return result
    except DotBridgeError:
        raise
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        raise DotBridgeError("Dot 交接失败，保留现有任务且未修改原工程：" + str(exc)[:350]) from exc


def project_binding(config, project):
    """Recheck original/converted project before approving the local plan."""
    try:
        return _source(config, project)[1]
    except DotBridgeError:
        raise
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        raise DotBridgeError("Dot 原工程绑定失败，请重新打开工程：" + str(exc)[:350]) from exc
