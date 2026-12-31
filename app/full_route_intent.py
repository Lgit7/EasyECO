"""Explicit route intent for the complete Skill flow. No network or geometry writes here."""
import hashlib,json,re
MODES=(("local","本地路径规划 · 多布局整板试布（离线）"),
       ("specified","AI / 明确路径直布（不使用 Freerouting）"),
       ("hybrid","混合：指定关键路径 + Freerouting 普通网"),
       ("freerouting","传统 Freerouting 布线"))
VALID={k for k,_ in MODES}

def hex_sha(value):
    return type(value) is str and bool(re.fullmatch(r"[a-fA-F0-9]{64}",value))

def api_config_hash(config):
    if not config.get("enabled") or config.get("mode")!="api" or not config.get("provider") or not config.get("model") or not config.get("url"):
        raise ValueError("仅已启用、完整配置的 API 模式可授权路径规划；账号和 Dot 模式暂未接入")
    # No key material is serialized. The approved provider/model/endpoint must
    # still match when the layout stage finishes.
    d={k:config[k] for k in ("provider","model","url","mode")}
    return hashlib.sha256(json.dumps(d,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def validate(policy, *, api_fingerprint=None, ui_mode=None, dot_authorized=False):
    p=dict(policy)
    if ui_mode is not None:
        if ui_mode not in VALID or ("route_engine" in p and p["route_engine"]!=ui_mode):
            raise ValueError("布线模式与工程 JSON 冲突")
        p["route_engine"]=ui_mode
    mode=p.setdefault("route_engine","specified" if api_fingerprint or "route_paths" in p or "route_paths_pcb_sha256" in p else "local")
    if mode not in VALID:
        raise ValueError("未知布线模式：请选择本地规划 / 指定路径 / 混合 / 传统")
    if api_fingerprint is not None and not hex_sha(api_fingerprint):
        raise ValueError("API 路径规划授权指纹无效")
    has_paths="route_paths" in p
    has_hash="route_paths_pcb_sha256" in p
    if type(dot_authorized) is not bool:
        raise ValueError("Dot authorization must be an explicit boolean")
    if dot_authorized:
        if mode!="specified" or api_fingerprint is not None or has_paths or has_hash:
            raise ValueError("Dot full Skill requires specified routing, no API and no precomputed routes")
        if p.get("preserve_layout") or p.get("layout_benchmark") or p.get("prefer_verified_benchmark"):
            raise ValueError("Dot full Skill requires independent placement, not a retained reference layout")
        return p
    if mode=="local":
        if api_fingerprint is not None or has_paths or has_hash:raise ValueError("本地模式不能同时指定外部 API 或预设路径")
    elif mode=="freerouting":
        if api_fingerprint is not None or has_paths or has_hash:
            raise ValueError("传统模式不能同时请求 API 或指定路径")
    elif api_fingerprint is not None:
        if has_paths or has_hash:
            raise ValueError("API 路径规划与预先提供的路径互斥")
    else:
        if not has_paths:
            raise ValueError("默认 AI/指定路径模式不静默切换 Freerouting；请显式授权 API，或在约束 JSON 提供同版 route_paths 和 route_paths_pcb_sha256，或手动选传统模式")
        if not isinstance(p["route_paths"],list) or not p["route_paths"] or not hex_sha(p.get("route_paths_pcb_sha256")):
            raise ValueError("指定路径必须非空且带 route_paths_pcb_sha256（实际传入布线阶段的 PCB SHA256）")
    return p
