"""API, official account-task agents, or user-mediated Dot task handoff."""
import base64,ctypes,json,os,ipaddress,ssl,socket
from pathlib import Path
from urllib import request,parse,error

HOME=Path(__file__).resolve().parent.parent
SKILLS=HOME/"skills"
CONFIG=Path(os.environ.get("LOCALAPPDATA",Path.home()))/"EasyECO"/"model.json"
PRESETS={
    "OpenAI": "https://api.openai.com/v1",
    "DeepSeek":"https://api.deepseek.com/v1",
    "Claude":"https://api.anthropic.com/v1",
    "Gemini":"https://generativelanguage.googleapis.com/v1beta/openai",
    "通义千问":"https://dashscope.aliyuncs.com/compatible-mode/v1",
    "智谱 GLM":"https://open.bigmodel.cn/api/paas/v4",
    "Ollama":"http://127.0.0.1:11434/v1",
    "LM Studio":"http://127.0.0.1:1234/v1",
    "自定义 OpenAI 兼容":""
}

def protect(raw,encrypt):
    class Blob(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("data",ctypes.c_void_p)]
    buf=ctypes.create_string_buffer(raw)
    src=Blob(len(raw),ctypes.addressof(buf));dst=Blob()
    fn=getattr(ctypes.windll.crypt32,"CryptProtectData" if encrypt else "CryptUnprotectData")
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise ValueError("Windows 用户密钥保护失败，请重新输入 API Key。")
    try:return ctypes.string_at(dst.data,dst.size)
    finally:ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.data))

def _raw():
    if not CONFIG.exists():return {}
    data=json.loads(CONFIG.read_text("utf8"))
    if not isinstance(data,dict):raise ValueError("AI 设置格式无效")
    return data

def _decode_profile(data):
    secret=data.get("secret","")
    # Only decrypt the selected API profile; account and Dot requests never
    # receive an API key.
    return dict(provider=data.get("provider","OpenAI"),url=data.get("url",PRESETS["OpenAI"]),
        model=data.get("model",""),key=protect(base64.b64decode(secret),False).decode() if secret else "")

def api_profile():
    data=_raw()
    return _decode_profile(data if data.get("mode","api")=="api" else data.get("api_profile",{}))

def load():
    data=_raw()
    mode=data.get("mode","api")
    if mode=="api":
        return dict(mode="api",enabled=bool(data.get("enabled",False)),**_decode_profile(data))
    if mode not in ("account","dot"):raise ValueError("未知 AI 模式")
    return dict(mode=mode,enabled=bool(data.get("enabled",False)),provider=data.get("provider",""),
        model=data.get("model",""),url="",key="",dot_dir=data.get("dot_dir",""))

def account_specs():
    import codex_backend
    out={codex_backend.NAME:dict(label=codex_backend.NAME,help=codex_backend.HELP,supported=True,kind="auto",
        status="官方 Codex CLI，复用 ChatGPT 登录，不读取登录令牌。"),
        "Sign in with ChatGPT":dict(label="Sign in with ChatGPT",help="https://developers.openai.com/siwc/token-sharing-open-source",
        kind="manual",supported=False,status="官方 OAuth 需 EasyECO 注册并验证资格；本版没有实现直接授权。可先用 Codex CLI。")}
    try:
        import account_agents
        out.update(account_agents.provider_specs())
    except ImportError:pass
    return out

def account_supported(provider):
    spec=account_specs().get(provider,{})
    return spec.get("supported",spec.get("kind")=="auto") is True

def account_probe(provider):
    import codex_backend
    if provider==codex_backend.NAME:return codex_backend.probe()
    if provider=="Sign in with ChatGPT":
        return dict(available=False,logged_in=None,detail="此版未实现 EasyECO 的 OAuth 注册。")
    import account_agents
    return account_agents.probe(provider)

def account_login(provider):
    import codex_backend
    if provider==codex_backend.NAME:return codex_backend.login_command()
    if provider=="Sign in with ChatGPT":return None
    import account_agents
    return account_agents.login_command(provider)

def save(c):
    if c["enabled"]:validate(c)
    mode=c.get("mode","api")
    old=_raw()
    api_old=({k:old.get(k,"") for k in ("provider","url","model","secret")}
        if old and old.get("mode","api")=="api" else old.get("api_profile",{}))
    data=dict(enabled=bool(c["enabled"]),mode=mode,provider=c.get("provider",""),model=c.get("model",""))
    if mode=="api":
        key=c.get("key","")
        data.update(url=c["url"],secret=base64.b64encode(protect(key.encode(),True)).decode() if key else "")
    elif api_old:
        # Keep an earlier API configuration encrypted, not in active account
        # task config, and never give it to another provider.
        data["api_profile"]=api_old
    if mode=="dot":data["dot_dir"]=c.get("dot_dir","")
    CONFIG.parent.mkdir(parents=True,exist_ok=True)
    tmp=CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False),"utf8")
    tmp.replace(CONFIG)

def validate(c,listing=False):
    mode=c.get("mode","api")
    if mode=="dot":
        from dot_bridge import DEFAULT_ROOT
        path=Path(c.get("dot_dir") or DEFAULT_ROOT)
        if not path.is_absolute() or ".." in path.parts:raise ValueError("Dot 任务目录必须为本机绝对路径。")
        return
    if mode=="account":
        provider=c.get("provider","")
        model=c.get("model","")
        import re
        if not account_supported(provider):raise ValueError("该账号入口尚无经过验证的自动任务适配，请使用官方客户端人工交接。")
        if model and (len(model)>128 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*",model)):
            raise ValueError("模型名称无效；留空使用本机官方默认模型。")
        return
    if mode!="api":raise ValueError("未知 AI 模式")
    u=parse.urlsplit(c["url"])
    host=u.hostname
    try:local=ipaddress.ip_address(host).is_loopback
    except ValueError:local=host=="localhost"
    if not host or u.username or u.password or u.query or u.fragment or not (u.scheme=="https" or local and u.scheme=="http"):
        raise ValueError("Base URL 必须使用 HTTPS 或本机 HTTP，不能含凭据或查询参数。")
    if not listing and not c["model"]:raise ValueError("请填写模型名称。")
    if not local and not c["key"]:raise ValueError("请填写 API Key。")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def call(c,system="",user="",listing=False):
    validate(c,listing)
    if c.get("mode","api")!="api":raise ValueError("账户 Agent 或 Dot 不使用 API Key 请求。")
    claude=c["provider"]=="Claude"
    headers={"Content-Type":"application/json","Accept":"application/json","User-Agent":"EasyECO/2"}
    if claude:headers.update({"anthropic-version":"2023-06-01","x-api-key":c["key"]})
    elif c["key"]:headers["Authorization"]="Bearer "+c["key"]
    path="/models" if listing else "/messages" if claude else "/chat/completions"
    body=dict(model=c["model"],messages=[dict(role="user",content=user)])
    if claude:body.update(system=system,max_tokens=8192)
    else:body["messages"].insert(0,dict(role="system",content=system))
    req=request.Request(c["url"].rstrip("/")+path,None if listing else json.dumps(body,ensure_ascii=False).encode(),headers)
    try:
        with request.build_opener(NoRedirect()).open(req,timeout=180) as resp:
            raw=resp.read(4_000_001)
        if len(raw)>4_000_000:raise ValueError("模型响应过大")
        data=json.loads(raw)
        if listing:return sorted(str(x["id"]) for x in data["data"])
        result=next(x["text"] for x in data["content"] if x["type"]=="text") if claude else data["choices"][0]["message"]["content"]
        if not isinstance(result,str) or not result.strip():raise ValueError("模型没有返回文本")
        return result.strip()
    except error.HTTPError as e:
        raise ValueError(f"模型服务 HTTP {e.code}，请检查地址、模型、密钥、额度和上下文长度。") from None
    except (OSError,error.URLError):raise ValueError("模型服务连接失败或超时，请检查地址、网络和证书。") from None
    except (KeyError,IndexError,StopIteration,TypeError,json.JSONDecodeError):raise ValueError("服务响应与所选 API 协议不符。") from None

# Stage-specific contracts. Preserve the existing downstream evaluation
# (allowed networks/components, physical geometry, DRC, signatures).
def _array(item,**kwargs):return dict(type="array",items=item,**kwargs)
def _object(props,required=None):return dict(type="object",properties=props,required=list(props) if required is None else required,additionalProperties=False)
_STRING=dict(type="string",minLength=1,maxLength=1200)
_NUM=dict(type="number")
_GROUP=dict(type="array",prefixItems=[_NUM,_NUM,_array(_STRING,minItems=1)],minItems=3,maxItems=3)
_NEAR=dict(type="array",items=_STRING,minItems=3,maxItems=3)
_PLAN=_object(dict(name=_STRING,size=_array(_NUM,minItems=2,maxItems=2),groups=_array(_GROUP),near=_array(_NEAR)),
    required=["name","size","groups"])
STAGE_SCHEMAS={
    "plan":_object(dict(reason=_STRING,priority=_array(_STRING),widths=dict(type="object",additionalProperties=_NUM),
        ground=_array(_STRING),plans=_array(_PLAN,maxItems=3))),
    "review":_object(dict(index=dict(type="integer",minimum=0,maximum=2),revise=dict(type="boolean"),note=_STRING)),
    "audit":_object(dict(note=_STRING,accept=dict(type="boolean")))}
def plan_schema(movable):
    # The receipt schema and local evaluator must agree before a job is sent.
    from copy import deepcopy
    schema=deepcopy(STAGE_SCHEMAS["plan"])
    count=3 if movable else 0
    schema["properties"]["plans"].update(minItems=count,maxItems=count)
    return schema

def review_schema(indices):
    from copy import deepcopy
    schema=deepcopy(STAGE_SCHEMAS["review"])
    allowed=sorted(indices)
    if not allowed:allowed=[0] # routing-only / no movable references
    if any(type(i) is not int or not 0<=i<=2 for i in allowed) or len(set(allowed))!=len(allowed):
        raise ValueError("Invalid original candidate indices")
    schema["properties"]["index"].update(minimum=min(allowed),maximum=max(allowed),enum=allowed)
    return schema

def _validate_stage(data,schema):
    # Restricted schema subset used by local contracts, never fetched from a provider.
    import math
    t=schema.get("type")
    valid={"object":lambda:isinstance(data,dict),"array":lambda:isinstance(data,list),
        "string":lambda:isinstance(data,str),"number":lambda:type(data) in (int,float) and math.isfinite(data),
        "integer":lambda:type(data) is int,"boolean":lambda:type(data) is bool}
    if t and (t not in valid or not valid[t]()):raise ValueError("账号 Agent 返回数据类型不符合任务约定")
    if "enum" in schema and not any(type(data) is type(x) and data==x for x in schema["enum"]):
        raise ValueError("Model response does not select an allowed candidate")
    for k,value in (("minLength",len(data) if isinstance(data,str) else None),
                    ("minItems",len(data) if isinstance(data,list) else None),("minimum",data if t in ("number","integer") else None)):
        if k in schema and value<schema[k]:raise ValueError("账号 Agent 返回数据范围错误")
    for k,value in (("maxLength",len(data) if isinstance(data,str) else None),
                    ("maxItems",len(data) if isinstance(data,list) else None),("maximum",data if t in ("number","integer") else None)):
        if k in schema and value>schema[k]:raise ValueError("账号 Agent 返回数据范围错误")
    if t=="object":
        props=schema.get("properties",{})
        if not set(schema.get("required",[]))<=set(data):raise ValueError("账号 Agent 返回缺少必填字段")
        extra=schema.get("additionalProperties",True)
        for k,v in data.items():
            if k in props:_validate_stage(v,props[k])
            elif isinstance(extra,dict):_validate_stage(v,extra)
            elif extra is False:raise ValueError("账号 Agent 返回未定义字段")
    elif t=="array":
        if schema.get("prefixItems"):
            for child,expected in zip(data,schema["prefixItems"]):_validate_stage(child,expected)
        elif isinstance(schema.get("items"),dict):
            for child in data:_validate_stage(child,schema["items"])
    return data

def structured(c,system,payload,*,stage=None,project=None,schema=None,images=None):
    mode=c.get("mode","api")
    if schema is None and stage=="plan" and "movable" in payload:
        schema=plan_schema(payload["movable"])
    if schema is None and stage=="review" and "valid_indices" in payload:
        schema=review_schema(payload["valid_indices"])
    specific_schema=schema is not None
    schema=schema or STAGE_SCHEMAS.get(stage)
    if mode=="dot":
        from dot_bridge import structured as handoff
        if c.get("dot_wait"):
            from dot_flow_runtime import structured as handoff
        if stage not in STAGE_SCHEMAS or project is None:raise ValueError("Dot 仅支持已绑定工程的 PCB 分阶段任务")
        return _validate_stage(handoff(c,system,payload,stage=stage,project=project,schema=schema),schema)
    if mode=="account":
        validate(c)
        if stage not in STAGE_SCHEMAS or not schema:raise ValueError("账户 Agent 仅支持 PCB 分阶段任务")
        import codex_backend
        provider=c["provider"]
        minimal=dict(mode="account",provider=provider,model=c.get("model",""))
        if provider==codex_backend.NAME:
            result=codex_backend.task_call(minimal,system,payload,schema)
        else:
            import account_agents
            result=account_agents.task_call(provider,minimal,system,payload,schema)
        return _validate_stage(result,schema)
    message=json.dumps(payload,ensure_ascii=False,separators=(",",":"))
    if images:
        if mode!="api" or stage!="audit" or len(images)!=2:raise ValueError("仅允许 API 试布复核使用两张铜层示意图")
        message=[dict(type="text",text=message)]
        for img in images:
            if c["provider"]=="Claude":
                message.append(dict(type="image",source=dict(type="base64",media_type="image/png",data=img)))
            else:message.append(dict(type="image_url",image_url=dict(url="data:image/png;base64,"+img)))
    text=call(c,system,message)
    if text.startswith("```"):text=text.split("\n",1)[-1].removesuffix("```").strip()
    try:
        data=json.loads(text)
        if not isinstance(data,dict):raise ValueError
    except ValueError:raise ValueError("模型没有返回有效 JSON 对象。") from None
    if specific_schema:_validate_stage(data,schema)
    return data
