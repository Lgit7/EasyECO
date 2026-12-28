"""Managed local result archives, never a component of source project evidence."""
from pathlib import Path
import hashlib,json,os,stat,shutil

NAME="EasyECO修复"
ROOT_MARK=".easyeco-output-root.json"
GROUP_MARK=".easyeco-source.json"
SCHEMA=1


def plain(path, directory=True):
    info=path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        raise ValueError("输出目录或标记不能是链接："+str(path))
    if directory and not stat.S_ISDIR(info.st_mode) or not directory and not stat.S_ISREG(info.st_mode):
        raise ValueError("输出路径类型不正确："+str(path))


def canonical(path):
    return os.path.normcase(str(Path(path).resolve()))


def read_marker(path, max_bytes=16384):
    plain(path,False)
    if path.stat().st_size>max_bytes:raise ValueError("Invalid EasyECO output marker size")
    result=json.loads(path.read_text("utf8"))
    if not isinstance(result,dict):raise ValueError("Invalid EasyECO output marker")
    return result


def root_record(base):
    return {"schema":SCHEMA,"kind":"EasyECO managed results","anchor":canonical(base)}


def archive(base, *, create=False):
    base=Path(base).resolve(strict=True);root=base/NAME
    if not os.path.lexists(root):
        if create:
            root.mkdir()
            with (root/ROOT_MARK).open("x",encoding="utf8") as w:json.dump(root_record(base),w,ensure_ascii=False)
        return root if create else None
    plain(root)
    marker=root/ROOT_MARK
    if not marker.is_file():
        if create:raise ValueError("同名目录不是 EasyECO 管理目录，请选择其他输出位置："+str(root))
        return None
    if read_marker(marker)!=root_record(base):
        raise ValueError("输出目录标记损坏或位置变化："+str(root))
    return root


def group_record(root,group,source):
    return {"schema":SCHEMA,"kind":"EasyECO source group","root":canonical(root),"name":group.name,"source":canonical(source)}


def valid_group(group,root):
    plain(group)
    m=read_marker(group/GROUP_MARK)
    if (m.get("schema")!=SCHEMA or m.get("kind")!="EasyECO source group" or m.get("root")!=canonical(root)
            or m.get("name")!=group.name or not isinstance(m.get("source"),str)):
        raise ValueError("Invalid EasyECO source archive group")
    return m


def containing_group(source):
    source=Path(source).resolve(strict=True)
    for p in source.parents:
        if p.name!=NAME:continue
        root=archive(p.parent)
        if root is None:continue
        rel=source.relative_to(root)
        if len(rel.parts)<3:raise ValueError("Select a real project inside the result archive")
        group=root/rel.parts[0];valid_group(group,root)
        return group
    return None


def normalized_source(source):
    p=Path(source).expanduser().resolve(strict=True)
    from project_input import CONVERTIBLE,saved_project
    return p if p.is_file() and p.suffix.lower() in CONVERTIBLE else saved_project(p)


def plan_output(source, *, create=False):
    source=normalized_source(source)
    previous=containing_group(source)
    if previous:return previous
    anchor=source.parent
    root=archive(anchor,create=create)
    if root is None and os.path.lexists(anchor/NAME):
        raise ValueError("同名输出目录没有 EasyECO 标记，请选择其他位置："+str(anchor/NAME))
    root=root or anchor/NAME
    stem=source.stem
    if not stem or stem in (".",".."):raise ValueError("Invalid project name")
    group=root/stem
    for candidate in (group,root/(stem+"-"+hashlib.sha256(canonical(source).encode()).hexdigest()[:12])):
        if os.path.lexists(candidate):
            try:m=valid_group(candidate,root)
            except (ValueError,OSError):continue
            if m["source"]==canonical(source):return candidate
            continue
        if create:
            candidate.mkdir()
            with (candidate/GROUP_MARK).open("x",encoding="utf8") as w:json.dump(group_record(root,candidate,source),w,ensure_ascii=False)
        return candidate
    raise ValueError("工程归档名冲突，请选择其他输出位置")


def allowed_destination(source,dest):
    """Only independent destinations, except an owned result tree within source."""
    source=Path(source).resolve(strict=True);dest=Path(dest)
    target=dest.resolve()
    if not target.is_relative_to(source):return not dest.absolute().is_relative_to(source)
    root=archive(source)
    if root is None or not target.is_relative_to(root):return False
    rel=target.relative_to(root)
    if len(rel.parts)<2:return False
    group=root/rel.parts[0];valid_group(group,root)
    # Check any existing ancestor beneath the managed root; no symlink or junction.
    for p in [dest,*dest.parents]:
        if not p.resolve().is_relative_to(root) or p.resolve()==root:break
        if os.path.lexists(p):plain(p)
    return True


def project_entries(root):
    """Walk source tree without traversing the exact owned archive at its root."""
    root=Path(root).resolve(strict=True);excluded=archive(root)
    if excluded is None and os.path.lexists(root/NAME):
        raise ValueError("同名输出目录未有认证标记，不能纳入源工程绑定："+str(root/NAME))
    def walk(base):
        for p in base.iterdir():
            if p==excluded:continue
            yield p
            info=p.lstat()
            if stat.S_ISDIR(info.st_mode) and not (stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400):yield from walk(p)
    yield from walk(root)


def copy_project(source,dest,*,symlinks=True):
    source=Path(source).resolve(strict=True);dest=Path(dest)
    if not allowed_destination(source,dest):raise ValueError("output must be an independent directory or a managed result")
    excluded=archive(source)
    if excluded is None and os.path.lexists(source/NAME):raise ValueError("Unmarked reserved result directory cannot be copied as design content")
    def skip(directory,names):
        return {NAME} if excluded and Path(directory).resolve()==source and NAME in names else set()
    return shutil.copytree(source,dest,symlinks=symlinks,ignore=skip)


def recover_origin(index, trusted_roots):
    """Only app-owned previous conversion directories plus matching evidence.
    Never follow an absolute origin field embedded in a general project tree.
    """
    p=Path(index).resolve(strict=True)
    if p.suffix.lower()!=".eprj3":return p
    parent=p.parent.parent
    if not any(parent.is_relative_to(Path(r).resolve()) for r in trusted_roots):return p
    if not parent.name.startswith("load-"):raise ValueError("旧转换副本无法核实原工程，请重新打开原始工程")
    try:
        m=read_marker(parent/"conversion-cache-evidence.json",8*1024**2)
        from project_input import CONVERTIBLE,sha,no_sidecars
        from conversion_cache import tree
        source=Path(m["source"]).resolve(strict=True)
        if (source.suffix.lower() not in CONVERTIBLE or m.get("independent_work_copy") is not True
                or Path(m["native_index"]).resolve()!=p or sha(source)!=m["source_sha256"]
                or tree(p.parent)!=m.get("files")):
            raise ValueError("conversion evidence mismatch")
        if source.suffix.lower() in (".eprj2",".eprj"):no_sidecars(source)
        return source
    except (ValueError,OSError,KeyError,TypeError) as exc:
        raise ValueError("旧转换副本无法核实原工程，请重新打开原始工程") from exc
