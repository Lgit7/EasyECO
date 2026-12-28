"""Bind layout checks to one trusted local installation, with a portable fallback."""
import hashlib,json,subprocess,sys
from pathlib import Path

NAME='pcb-schematic-layout'
BUNDLED=Path(__file__).resolve().parent.parent/'skills'/NAME
INSTALLED=Path.home()/'.codex'/'skills'/NAME
ROOT=(INSTALLED if (INSTALLED/'SKILL.md').is_file() else BUNDLED).resolve()
SCRIPTS=ROOT/'scripts'

def snapshot():
    files={}
    for f in sorted(ROOT.rglob('*')):
        if not f.is_file() or f.suffix not in {'.md','.py','.json'}:continue
        if not f.resolve().is_relative_to(ROOT):
            if f.suffix=='.py':raise ValueError('Skill 脚本越界')
            continue
        files[f.relative_to(ROOT).as_posix()]=hashlib.sha256(f.read_bytes()).hexdigest()
    for key in ['SKILL.md','references/acceptance.md','references/layout-routing.md',
                'scripts/design_lookup.py','scripts/cluster_review.py','scripts/cluster_compare.py',
                'scripts/route_audit.py','scripts/board_preflight.py','scripts/composition.py']:
        if key not in files:raise ValueError('布局 Skill 缺少 '+key)
    return dict(root=str(ROOT),files=files)

def run(folder,name,*args,alias=None):
    file=folder/((alias or name)+'.txt')
    cmd=[sys.executable,'-E','-s','-B','-X','utf8',str(SCRIPTS/(name+'.py')),*map(str,args)]
    p=subprocess.run(cmd,cwd=SCRIPTS,capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    file.write_bytes(p.stdout+p.stderr)
    if p.returncode or not p.stdout.strip():
        raise ValueError(f'Skill {name} 未完成，见 {file} '+p.stderr.decode('utf8','replace')[-350:])
    return file.name

def prepare(index,folder,parts):
    from pcb_review import inspect_project
    from bom import inventory
    pages=inspect_project(index)[3]
    items=inventory(index)
    nets=sorted({v for p in parts.values() for v in p['pins'].values() if v})
    terms=sorted({str(x.get('Manufacturer Part') or x.get('Name') or '') for x in items.values()})
    query=' '.join([index.stem,*terms,*nets])[:3500]
    result=[run(folder,'design_lookup',query),run(folder,'design_lookup','--case','page',alias='page-reference')]
    for n,page in enumerate(pages,1):
        # Legacy reader expects a final delimiter on deleted records. Normalize only a scratch copy.
        lines=page.read_text('utf-8-sig').splitlines()
        if any(x.endswith('||') and not x.endswith('|||') for x in lines):
            page=(folder/f'page-{n}-normalized.esch2').resolve()
            page.write_text('\n'.join(x+'|' if x.endswith('||') and not x.endswith('|||') else x for x in lines)+'\n','utf8')
        for script in ('schematic_review','cluster_review','composition'):
            result.append(run(folder,script,page,alias=f'page-{n}-{script}'))
    return dict(query=query,reports=result,scope='自动初筛，原生图面与独立签收另核')

def placement(folder,before,board,ground):
    board=board.resolve()
    return [run(folder,'cluster_compare',before.resolve(),board.resolve()),run(folder,'cluster_review',board),
            run(folder,'composition',board,'--ref',ground)]
