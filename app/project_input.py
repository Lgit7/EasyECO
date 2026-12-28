"""Resolve complete EasyEDA projects; import archives only into independent offline copies."""
from pathlib import Path, PurePosixPath
import hashlib
import base64
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
import sqlite3
from contextlib import closing
import sys
import uuid as uuidlib

ROOT = Path(__file__).resolve().parent
PROJECT_FILTER = "嘉立创工程 (*.eprj3 *.epro2 *.eprj2 *.eprj *.epro);;工程文件内文档 (*.epcb2 *.esch2);;单独库（非工程） (*.elib);;所有文件 (*)"
CONVERTIBLE = frozenset({".epro2",".epro",".eprj2",".eprj"})
LEGACY = {".eprj", ".eprj2", ".epro", ".elib"}
ARCHIVE_LIMIT = 1024 * 1024 * 512
MIN_FREE = 2 * 1024**3
SQLITE_LIMIT = 512 * 1024**2
EXPORT_LIMIT = 64 * 1024**2
TRANSFER_LIMIT = 16 * 1024**2
TRANSFER_CHUNK = 512 * 1024


def progress(message):
    print("EASYECO_PROGRESS "+message,file=sys.stderr,flush=True)


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def possible_input(path):
    p=Path(path)
    return p.is_dir() or (p.is_file() and p.suffix.lower() in {".eprj3",".epro2",".epcb2",".esch2",*LEGACY})


def saved_project(path):
    """Select a full index, including a project folder or a contained document."""
    p=Path(path).expanduser().resolve(strict=True)
    if p.is_dir():
        indexes=[x for x in p.iterdir() if x.is_file() and x.suffix.lower()==".eprj3"]
        if len(indexes)!=1:
            raise ValueError("工程文件夹必须包含唯一 .eprj3 索引")
        p=indexes[0]
    elif p.suffix.lower() in (".epcb2",".esch2"):
        matches=[]
        for parent in p.parents:
            # Accept only a real document inside its normal project tree.
            rel=p.relative_to(parent)
            if rel.parts[0].lower() not in ("pcb","sch"):
                continue
            found=[x for x in parent.iterdir() if x.is_file() and x.suffix.lower()==".eprj3"]
            matches.extend(found)
        if len(matches)!=1:
            raise ValueError("单独 PCB/原理图文件不包含完整工程；请选择配套 .eprj3")
        p=matches[0]
    if not p.is_file() or p.suffix.lower()!=".eprj3":
        if p.suffix.lower()==".elib":
            raise ValueError(".elib 是独立器件库，不是 PCB 工程；请打开含该器件的完整嘉立创工程。")
        if p.suffix.lower() in CONVERTIBLE:
            raise ValueError("请从桌面材料/打开工程入口执行原生转换，而非把旧格式当作 .eprj3。")
        raise ValueError("请选择 .eprj3/.epro2/.eprj2/.eprj/.epro 或完整工程文件夹")
    from pcb_review import inspect_project
    inspect_project(p,allow_pcb_only=True)
    return p


def validate_shape(docs, sch_count):
    pcb_count=sum(k=="PCB" for k,_ in docs)
    sheets=sum(k=="SCH_PAGE" for k,_ in docs)
    if pcb_count!=1 or (sheets and sch_count!=1) or (not sheets and sch_count!=0):
        raise ValueError("当前支持一块 PCB（可无原理图或含一个原理图文档组）；多板或不完整文档组需先在嘉立创分别导出。")
    return docs


def safe_zip(z):
    entries=z.infolist()
    if not entries or len(entries)>20000 or sum(x.file_size for x in entries)>ARCHIVE_LIMIT:
        raise ValueError("归档为空或超出安全解压上限（512 MiB / 20000 项）")
    seen=set()
    for info in entries:
        name=info.filename
        q=PurePosixPath(name)
        mode=info.external_attr >> 16
        if (not name or name.startswith("/") or chr(92) in name or
                any(part in ("..",".") or ":" in part for part in q.parts) or
                not q.parts or stat.S_ISLNK(mode) or info.flag_bits & 1 or
                name.rstrip("/").casefold() in seen):
            raise ValueError("归档含不安全、重复或加密的路径")
        seen.add(name.rstrip("/").casefold())
    if z.testzip():
        raise ValueError("归档 CRC 验证失败")


def add_doc(docs,kind,ident):
    if not isinstance(ident,str) or not ident.strip() or (kind,ident) in docs:
        raise ValueError("原生文档身份缺失或重复")
    docs.add((kind,ident))


def legacy_zip_documents(z):
    if "project.json" not in z.namelist():
        raise ValueError("不是受支持的旧版 .epro 工程归档")
    info=json.loads(z.read("project.json"))
    if not isinstance(info,dict):
        raise ValueError("旧版工程元数据无效")
    docs=set(); files=set()
    for group,kind,folder,suffix in (("pcbs","PCB","PCB",".epcb"),("panels","PANEL","PANEL",".epan")):
        for ident in info.get(group,{}):
            add_doc(docs,kind,ident)
            files.add(folder+"/"+ident+suffix)
    schematics=info.get("schematics",{})
    if not isinstance(schematics,dict):
        raise ValueError("旧版原理图元数据无效")
    for sid,sch in schematics.items():
        if not isinstance(sch,dict) or not isinstance(sch.get("sheets"),list):
            raise ValueError("旧版图页元数据缺失")
        for page in sch["sheets"]:
            add_doc(docs,"SCH_PAGE",page["uuid"])
            files.add("SHEET/"+sid+"/"+str(page["id"])+".esch")
    actual={n for n in z.namelist() if n.lower().endswith((".esch",".epcb",".epan"))}
    if actual!=files:
        raise ValueError("旧版工程清单与实际图页/板/拼板文档不一致")
    boards=info.get("boards",{})
    if schematics:
        if len(boards)!=1:
            raise ValueError("旧版工程必须有唯一关联板")
        b=next(iter(boards.values()))
        if b.get("schematic") not in schematics or b.get("pcb") not in info.get("pcbs",{}):
            raise ValueError("旧版工程板和原理图关联无效")
    return validate_shape(docs,len(schematics))


def archive_documents(path):
    """Validate original archive and inventory PCB/SCH_PAGE/PANEL documents."""
    suffix=Path(path).suffix.lower()
    with zipfile.ZipFile(path) as z:
        safe_zip(z)
        if suffix==".epro":
            return legacy_zip_documents(z)
        if suffix!=".epro2" or "project2.json" not in z.namelist():
            raise ValueError("不是受支持的嘉立创 V3 .epro2 原生工程")
        if not isinstance(json.loads(z.read("project2.json")),dict):
            raise ValueError("无效的原生工程元数据")
        epru=[n for n in z.namelist() if n.lower().endswith(".epru")]
        if len(epru)!=1:
            raise ValueError("需要恰好一个原生 .epru 文档")
        docs=set()
        with z.open(epru[0]) as raw:
            for number,line in enumerate(io.TextIOWrapper(raw,encoding="utf-8-sig"),1):
                line=line.strip()
                if not line:
                    continue
                if "||" not in line:
                    raise ValueError(f"原生归档第 {number} 行缺少记录分隔")
                h,body=line.split("||",1)
                if json.loads(h).get("type")!="DOCHEAD":
                    continue
                d=json.loads(body.removesuffix("|"))
                kind=d.get("docType")
                if kind in ("PCB","SCH_PAGE","SCH","PANEL"):
                    add_doc(docs,kind,d.get("uuid"))
    return validate_shape({x for x in docs if x[0]!="SCH"},sum(k=="SCH" for k,_ in docs))


def no_sidecars(path):
    for suffix in ("-wal","-shm","-journal"):
        if Path(str(path)+suffix).exists():
            raise ValueError("SQLite 工程存在活动 WAL/SHM/journal；请在嘉立创保存并关闭该工程后再打开，避免遗漏未合并数据。")


def sqlite_documents(copy,allow_old=False):
    """Read only the public project structure from the *isolated* SQLite copy."""
    with copy.open("rb") as stream:
        if stream.read(16)!=b"SQLite format 3"+bytes([0]):
            raise ValueError("不是有效的嘉立创 SQLite 工程")
    with closing(sqlite3.connect(copy.as_uri()+"?mode=ro&immutable=1",uri=True)) as conn:
        integrity=conn.execute("PRAGMA quick_check").fetchall()
        if integrity!=[("ok",)]:
            raise ValueError("SQLite 工程完整性检查失败；请在嘉立创修复并保存后重试")
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('projects','project_structures')")}
        if tables!={"projects","project_structures"}:
            if allow_old:
                return None
            raise ValueError("SQLite V3 缺少工程结构，不能验证原生导出")
        cols={r[1] for r in conn.execute("PRAGMA table_info(projects)")}
        struct_cols={r[1] for r in conn.execute("PRAGMA table_info(project_structures)")}
        if not {"uuid","name","branch_uuid"}<=cols or not {"project_uuid","branch_uuid","ticket","structure"}<=struct_cols:
            if allow_old:
                return None
            raise ValueError("SQLite V3 活动分支结构不受支持")
        projects=conn.execute("SELECT uuid,name,branch_uuid FROM projects").fetchall()
        if len(projects)!=1 or not projects[0][0] or not projects[0][2]:
            raise ValueError("SQLite 必须有唯一工程和活动分支")
        uid,_,branch=projects[0]
        rows=conn.execute("SELECT structure FROM project_structures WHERE project_uuid=? AND branch_uuid=? AND ticket=(SELECT MAX(ticket) FROM project_structures WHERE project_uuid=? AND branch_uuid=?)",(uid,branch,uid,branch)).fetchall()
        structures=[json.loads(r[0]) for r in rows]
    if not structures or any(x!=structures[0] for x in structures[1:]):
        raise ValueError("SQLite 活动分支缺少唯一最新工程结构")
    data=structures[0]
    if not isinstance(data,dict):
        raise ValueError("工程结构不是对象")
    boards,schematics=data.get("boards",{}),data.get("schematics",{})
    docs=set()
    for group,kind in (("pcbs","PCB"),("sheets","SCH_PAGE"),("panels","PANEL")):
        for ident,item in data.get(group,{}).items():
            if not isinstance(item,dict) or item.get("uuid")!=ident:
                raise ValueError("SQLite 工程文档身份不一致")
            if group=="sheets" and item.get("schematic_uuid") not in schematics:
                raise ValueError("SQLite 图页未关联原理图")
            if group=="pcbs" and schematics and item.get("board") not in boards:
                raise ValueError("SQLite PCB 未关联板")
            add_doc(docs,kind,ident)
    if schematics:
        if len(boards)!=1 or any(s.get("board") not in boards for s in schematics.values()):
            raise ValueError("SQLite 原理图与板关联无效")
    return validate_shape(docs,len(schematics))


def output_documents(idx):
    from pcb_review import inspect_project
    from native_drc import uuid
    _,_,board,pages=inspect_project(idx,allow_pcb_only=True)
    panels=sorted((idx.parent/"panel").rglob("*.epan2"))
    return {("PCB",uuid(board,"PCB"))}|{("SCH_PAGE",uuid(p,"SCH_PAGE")) for p in pages}|{("PANEL",uuid(p,"PANEL")) for p in panels}


def import_parent(output=None):
    if output:return Path(output).resolve()/"_imports"
    return Path(os.environ.get("LOCALAPPDATA",Path.home()))/"EasyECO"/"Imports"


def disk_guard(where):
    volumes={str(Path(where).resolve().anchor),os.environ.get("SystemDrive","C:")+"\\"}
    for volume in volumes:
        drive=volume.strip()
        if drive and shutil.disk_usage(drive).free < MIN_FREE:
            raise ValueError(f"{drive} 可用空间低于 2 GiB，已停止原生导入")


def cli(*args, closing=False, where=None):
    exe=shutil.which("lceda-pro")
    if not exe:
        raise OSError("未找到 lceda-pro，请先配置嘉立创 EDA 专业版 CLI")
    if not closing and where:
        disk_guard(where)
    proc=subprocess.run([exe,*map(str,args)],input=b"",capture_output=True,timeout=150)
    try:
        response=json.loads(proc.stdout.decode("utf-8-sig"))
    except (ValueError,UnicodeError) as exc:
        raise ValueError("无法读取嘉立创原生 CLI 回执："+proc.stderr.decode("utf8","replace")[:300]) from exc
    if proc.returncode or response.get("ok") is not True:
        raise ValueError("嘉立创原生导入失败："+str(response.get("error"))[:500])
    return response.get("value")


def import_archive(source, output=None):
    source=Path(source).resolve(strict=True)
    if source.suffix.lower() not in (".epro2",".epro"):
        raise ValueError("仅支持经过验证的 .epro2/.epro 原生归档")
    progress("检查原生归档及文档清单")
    expected=archive_documents(source)
    original_hash=sha(source)
    parent=import_parent(output)
    disk_guard(parent)
    parent.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix="import-",dir=parent))
    incoming=work/("source"+source.suffix.lower())
    native=work/"native"
    native.mkdir()
    shutil.copy2(source,incoming)
    if sha(incoming)!=original_hash or sha(source)!=original_hash:
        raise ValueError("原生导入前源文件摘要变化")
    # CLI has a 1 MiB code limit. Keep the initial documented path-based
    # import short; use scoped chunked File bytes only if no readable file was
    # returned, never after an import attempt with an unknown outcome.
    total=incoming.stat().st_size
    path_probe="let file;for(const path of "+json.dumps([str(incoming),incoming.as_posix(),incoming.as_uri()])+"){try{file=await eda.sys_FileSystem.readFileFromFileSystem(path);}catch(e){}if(file)break;}if(!file)return {readMissing:true};"
    import_code=(
        "if(!file||file.size!=="+str(total)+")throw Error('source size mismatch');"
        "let checked=false;let sum=null;const subtle=globalThis.crypto?.subtle;"
        "if(subtle&&typeof subtle.digest==='function'){try{sum=await subtle.digest('SHA-256',await file.arrayBuffer());}catch(e){sum=null;}}"
        "if(sum){const got=Array.from(new Uint8Array(sum),x=>x.toString(16).padStart(2,'0')).join('');"
        "if(got!=="+json.dumps(original_hash)+")throw Error('source SHA256 mismatch');checked=true;}"
        "const project=await eda.sys_FileManager.importProjectByProjectFile(file,'JLCEDA Pro',{},"
        "{operation:'Offline Client Local Path',folderPath:"+json.dumps(str(native))+"});"
        "return project?{imported:true,uuid:project.uuid||null,friendlyName:project.friendlyName||null,sourceHashChecked:checked}:null;"
    )
    progress("正在调用嘉立创离线会话导入工程副本")
    session=cli("open","--headless","true","--mode","offline",where=work)
    sid=str(session.get("sessionId","")) if isinstance(session,dict) else ""
    if not sid:
        raise ValueError("未获得独立原生会话")
    transfer_key="__EasyECO_"+uuidlib.uuid4().hex
    chunked=False
    transfer_mode="native_path"
    def invoke_code(code,name):
        if len(code.encode("utf8"))>=900000:
            raise ValueError("原生导入代码超过安全传输上限")
        js=work/name
        js.write_text(code,encoding="utf8")
        try:
            return cli("invoke","--session",sid,"--timeout","120000","--code-file",js,where=work)
        finally:
            # Only temporary transfer scripts may contain a second copy of the
            # user's bytes. Remove our exact generated file; keep the source
            # archive, output, SHA and evidence for inspection.
            if name=="transfer.js":
                js.unlink(missing_ok=True)
    try:
        if session.get("headless") is not True or str(session.get("mode","")).lower()!="offline":
            raise ValueError("非离线独立会话，停止导入")
        result=invoke_code(path_probe+import_code,"import.js")
        if isinstance(result,dict) and result.get("readMissing") is True:
            if total>TRANSFER_LIMIT:
                raise ValueError("嘉立创未能读取隔离归档路径，归档又大于16MiB分片上限；请先在嘉立创原生导入该副本并选择 .eprj3 工程目录。")
            if total<=TRANSFER_CHUNK:
                transfer_mode="inline_file"
                encoded=base64.b64encode(incoming.read_bytes()).decode("ascii")
                code=("const bytes=Uint8Array.from(atob("+json.dumps(encoded)+"),c=>c.charCodeAt(0));"
                      "const file=new File([bytes],"+json.dumps(source.name)+");")
                result=invoke_code(code+import_code,"transfer.js")
            else:
                chunked=True;transfer_mode="chunked_file"
                pieces=(total+TRANSFER_CHUNK-1)//TRANSFER_CHUNK
                received=0
                progress("路径读取不可用，开始校验分片传入原生 File")
                with incoming.open("rb") as stream:
                    for i in range(pieces):
                        raw=stream.read(TRANSFER_CHUNK)
                        if not raw:
                            raise ValueError("原生归档分片读取不完整")
                        encoded=base64.b64encode(raw).decode("ascii")
                        key=json.dumps(transfer_key)
                        code=("const key="+key+";const i="+str(i)+";const expectedSize="+str(len(raw))+";"
                              "if(i===0){if(globalThis[key])throw Error('unexpected transfer state');globalThis[key]={chunks:[],size:0};}"
                              "const state=globalThis[key];if(!state||state.chunks.length!==i)throw Error('isolated session transfer state lost');"
                              "const bytes=Uint8Array.from(atob("+json.dumps(encoded)+"),c=>c.charCodeAt(0));"
                              "if(bytes.length!==expectedSize)throw Error('chunk size mismatch');"
                              "state.chunks.push(bytes);state.size+=bytes.length;"
                              "return {index:i,count:state.chunks.length,size:state.size};")
                        ack=invoke_code(code,"transfer.js")
                        received+=len(raw)
                        if ack!={"index":i,"count":i+1,"size":received}:
                            raise ValueError("原生归档分片回执不一致")
                        progress(f"原生 File 分片 {i+1}/{pieces} 已核对")
                    if stream.read(1) or received!=total:
                        raise ValueError("原生归档分片字节数不一致")
                code=("const key="+json.dumps(transfer_key)+";const state=globalThis[key];"
                      "if(!state||state.chunks.length!=="+str(pieces)+"||state.size!=="+str(total)+")throw Error('incomplete transfer');"
                      "const file=new File(state.chunks,"+json.dumps(source.name)+");delete globalThis[key];")
                result=invoke_code(code+import_code,"transfer.js")
        if not isinstance(result,dict) or result.get("imported") is not True or not result.get("uuid") or not result.get("friendlyName"):
            raise ValueError("原生导入未给出成功回执")
    finally:
        try:
            if chunked:
                # Clear only our unique state in the independent session.
                invoke_code("delete globalThis["+json.dumps(transfer_key)+"];return true;","cleanup.js")
        finally:
            cli("session","close","--session",sid,"--destroy","true",closing=True)
    if sha(source)!=original_hash or sha(incoming)!=original_hash:
        raise ValueError("原生导入后源文件摘要变化")
    indexes=list(native.rglob("*.eprj3"))
    if len(indexes)!=1:
        raise ValueError("原生导入后未获得唯一 .eprj3 工程")
    idx=saved_project(indexes[0])
    progress("核对转换后的实际原理图、PCB 和拼板文档身份")
    actual=output_documents(idx)
    if actual!=expected:
        raise ValueError("导入后的 PCB/原理图文档身份与原生归档不一致")
    (work/"import-evidence.json").write_text(json.dumps({
        "source":str(source),"sha256":original_hash,"native_index":str(idx),
        "document_count":len(actual),"document_ids":sorted(actual),"source_unchanged":True,
        "transfer_mode":transfer_mode,"source_hash_checked_by_client":result.get("sourceHashChecked") is True
    },ensure_ascii=False,indent=2),encoding="utf8")
    return idx


def import_sqlite(source,output=None):
    source=Path(source).resolve(strict=True)
    suffix=source.suffix.lower()
    if suffix not in (".eprj2",".eprj"):
        raise ValueError("不是嘉立创 SQLite 工程")
    if not 16<=source.stat().st_size<=SQLITE_LIMIT:
        raise ValueError("SQLite 工程大小异常或超出安全上限（512 MiB）")
    no_sidecars(source)
    original=sha(source)
    parent=import_parent(output);disk_guard(parent);parent.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix="sqlite-import-",dir=parent))
    copy_dir=work/"sqlite";copy_dir.mkdir();copy=copy_dir/source.name
    progress("复制旧版工程并核对源文件摘要")
    shutil.copy2(source,copy);no_sidecars(source)
    if sha(copy)!=original or sha(source)!=original:
        raise ValueError("复制时原工程发生变化，请保存并关闭后重试")
    expected=sqlite_documents(copy,allow_old=suffix==".eprj")
    progress("正在离线打开 SQLite 副本，必要时由嘉立创原生升级")
    session=cli("open","--path",copy,"--mode","offline","--headless","true",where=work)
    sid=str(session.get("sessionId","")) if isinstance(session,dict) else ""
    if not sid:
        raise ValueError("未获得独立 SQLite 会话")
    try:
        actual_path=Path(session.get("path","")).resolve()
        allowed={copy.resolve()}
        if suffix==".eprj":
            allowed.add(copy.with_suffix(".eprj2").resolve())
        if actual_path not in allowed or session.get("headless") is not True or str(session.get("mode","")).lower()!="offline":
            raise ValueError("原生会话没有打开指定隔离副本，停止转换")
        progress("正在由嘉立创导出 V3 归档并读取原生文档身份")
        js=work/"export.js"
        js.write_text(
            "for(let i=0;i<45;i++){if(await eda.dmt_Project.waitForReady())break;if(i===44)throw Error('project not ready');await new Promise(r=>setTimeout(r,300));}"
            "const p=await eda.dmt_Project.getCurrentProjectInfo();if(!p?.uuid)throw Error('no project');"
            "const pcb=(await eda.dmt_Pcb.getAllPcbsInfo()).map(x=>x.uuid);"
            "const sch=(await eda.dmt_Schematic.getAllSchematicsInfo()).map(x=>x.uuid);"
            "const sheets=(await eda.dmt_Schematic.getAllSchematicPagesInfo()).map(x=>x.uuid);"
            "const panels=(await eda.dmt_Panel.getAllPanelsInfo()).map(x=>x.uuid);"
            "const f=await eda.sys_FileManager.getProjectFile('exported',undefined,'epro2');"
            "if(!f?.size||f.size>"+str(EXPORT_LIMIT)+")throw Error('empty or oversized export');"
            "const data=await new Promise((ok,no)=>{const r=new FileReader();r.onload=()=>ok(r.result.split(',')[1]);r.onerror=no;r.readAsDataURL(f)});"
            "return {project:{uuid:p.uuid,name:p.friendlyName},pcb,sch,sheets,panels,name:f.name,size:f.size,data};",
            encoding="utf8")
        result=cli("invoke","--session",sid,"--timeout","120000","--code-file",js,where=work)
        if not isinstance(result,dict) or not result.get("project",{}).get("uuid"):
            raise ValueError("未获得原生旧工程导出回执")
        session_docs=set()
        for field,kind in (("pcb","PCB"),("sheets","SCH_PAGE"),("panels","PANEL")):
            for ident in result[field]:
                add_doc(session_docs,kind,ident)
        validate_shape(session_docs,len(result["sch"]))
        if expected is not None and session_docs!=expected:
            raise ValueError("SQLite 独立活动分支与原生会话文档身份不一致")
        expected=session_docs
        raw=base64.b64decode(result["data"],validate=True)
        if not raw or len(raw)!=result["size"] or len(raw)>EXPORT_LIMIT:
            raise ValueError("原生导出字节长度错误或超出安全上限")
        archive=work/"exported.epro2";archive.write_bytes(raw)
        if archive_documents(archive)!=expected:
            raise ValueError("原生导出归档丢失或改变了源工程文档")
    finally:
        cli("session","close","--session",sid,"--destroy","true",closing=True)
    no_sidecars(source)
    if sha(source)!=original:
        raise ValueError("转换后原 SQLite 工程发生变化，请关闭编辑器重试")
    # The exporter may upgrade only the isolated copy. Native ZIP import then
    # independently verifies the real eprj3 PCB/schematic/panel identities.
    progress("原生归档导出成功，正在导入独立 .eprj3 副本")
    idx=import_archive(archive,work)
    if output_documents(idx)!=expected or sha(source)!=original:
        raise ValueError("旧工程转换后文档身份或源文件摘要发生变化")
    (work/"legacy-conversion-evidence.json").write_text(json.dumps({
        "source":str(source),"source_sha256":original,"source_unchanged":True,
        "isolated_sqlite":str(copy),"exported_archive":str(archive),"archive_sha256":sha(archive),
        "native_index":str(idx),"document_ids":sorted(expected),"legacy_format":suffix,
        "source_evidence":"sqlite_active_structure_and_native_session" if suffix==".eprj2" else "official_session_after_isolated_upgrade"
    },ensure_ascii=False,indent=2),encoding="utf8")
    return idx


def resolve_project(path, output=None):
    p=Path(path).expanduser().resolve(strict=True)
    if p.is_file() and p.suffix.lower() in CONVERTIBLE:
        from conversion_cache import resolve_cached
        converter=import_sqlite if p.suffix.lower() in (".eprj2",".eprj") else import_archive
        return resolve_cached(p,output,converter)
    return saved_project(p)


if __name__=="__main__":
    import sys
    try:
        print(json.dumps({"project_index":str(resolve_project(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else None))},ensure_ascii=False))
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,sqlite3.Error,zipfile.BadZipFile,subprocess.SubprocessError) as exc:
        print(json.dumps({"error":str(exc)},ensure_ascii=False))
        sys.exit(2)
