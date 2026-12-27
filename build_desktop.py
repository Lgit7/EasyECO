"""Build a private Windows runtime. The native EDA and PCB skills stay external."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import argparse
from install_skill import MODULES

ROOT=Path(__file__).resolve().parent


def build(dest):
    if os.name!="nt":
        raise RuntimeError("Windows only")
    from PIL import Image,ImageDraw
    src=Path(sys.base_prefix)
    site=Path(sys.prefix)/"Lib/site-packages"
    dest=dest.resolve()
    dest.mkdir(parents=True,exist_ok=False)
    runtime=dest/"runtime"
    runtime.mkdir()
    app=dest/"app"
    app.mkdir()
    for name in [*MODULES,"desktop","desktop_tasks","doctor","diagnose","repair_format","route_screen","slide_replay","replay"]:
        shutil.copy2(ROOT/(name+".py"),app)
    for name in ("DESKTOP.md","README.md"):
        shutil.copy2(ROOT/name,app)
    shutil.copytree(ROOT/"examples",app/"examples")
    for pattern in ("python*.dll","vcruntime*.dll","python.exe","pythonw.exe","LICENSE.txt"):
        for f in src.glob(pattern):
            shutil.copy2(f,runtime)
    ignore=shutil.ignore_patterns("__pycache__","site-packages","test","tests","idlelib","ensurepip","tkinter","turtledemo","*.pyc")
    for folder in ("Lib","DLLs"):
        shutil.copytree(src/folder,runtime/folder,ignore=ignore)
    packages=runtime/"Lib/site-packages"
    packages.mkdir()
    for pattern in ("numpy","numpy.libs","shapely","shapely.libs","numpy-*.dist-info","shapely-*.dist-info","pyqt6*.dist-info"):
        for f in site.glob(pattern):
            shutil.copytree(f,packages/f.name,ignore=ignore)
    qt=site/"PyQt6"
    for pattern in ("__init__.py","sip*.pyd","QtCore.pyd","QtGui.pyd","QtWidgets.pyd",
                    "Qt6/bin/Qt6Core.dll","Qt6/bin/Qt6Gui.dll","Qt6/bin/Qt6Widgets.dll",
                    "Qt6/bin/*140*.dll","Qt6/plugins/platforms/*.dll","Qt6/plugins/styles/*.dll"):
        for f in qt.glob(pattern):
            dst=packages/f.relative_to(site)
            dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copy2(f,dst)
    icon=Image.new("RGBA",(256,256))
    draw=ImageDraw.Draw(icon)
    draw.rounded_rectangle((0,0,255,255),radius=60,fill="#007b70")
    draw.line((64,64,64,192),fill="white",width=16)
    for y,x in [(64,180),(128,145),(192,180)]:
        draw.line((64,y,x,y),fill="white",width=16)
        draw.ellipse((x-20,y-20,x+20,y+20),outline="white",fill="#007b70",width=12)
    icon.save(app/"easyeco.ico")
    compiler=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(compiler),"/nologo","/target:winexe","/win32icon:"+str(app/"easyeco.ico"),
                    "/out:"+str(dest/"EasyECO.exe"),str(ROOT/"EasyECOLauncher.cs")],check=True)
    subprocess.run([str(runtime/"python.exe"),"-E","-s","-B","-c",
                    "import shapely,numpy;from PyQt6.QtWidgets import QApplication;import desktop"],cwd=app,check=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("new_directory",type=Path)
    build(parser.parse_args().new_directory)
