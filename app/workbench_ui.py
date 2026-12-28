"""Native Qt workbench palette and presentation helpers; no design/engine logic."""
from string import Template

PALETTES={
    "light":dict(base="#F3F5F7",surface="#FFFFFF",subtle="#F8FAFC",line="#DCE3EA",fg="#182B3A",muted="#586C7B",accent="#087F73",onaccent="#FFFFFF",active="#E1F1EF",activefg="#086A60",hover="#EDF4F5",input="#FFFFFF",header="#EAF0F4",scroll="#B7C6CF",disabled="#9BA8B2",good="#187549",goodbg="#E5F4EB",warn="#91560D",warnbg="#FFF0D7",bad="#AC3238",badbg="#FCE9EA",running="#235B91",runningbg="#E7F1FC",fill="#8A511A",cached="#087F73",pour="#026E84",keepout="#923584",top="#B63C43",bottom="#2868BD",inner="#A3612E"),
    "dark":dict(base="#141D27",surface="#1E2936",subtle="#263240",line="#344454",fg="#E5ECF1",muted="#A6B6C5",accent="#38BFB0",onaccent="#142C2C",active="#254941",activefg="#97E9DB",hover="#293C48",input="#17222E",header="#293747",scroll="#526475",disabled="#738494",good="#85D7A3",goodbg="#274438",warn="#FFD08A",warnbg="#4B3B2C",bad="#FFADB0",badbg="#522F39",running="#9ECCFC",runningbg="#2C425F",fill="#F3B873",cached="#75D8C3",pour="#65CDE0",keepout="#EAABDF",top="#F17F88",bottom="#8CB9FA",inner="#E7B27D"),
}

_QSS=Template("""
QWidget {font-family:'Microsoft YaHei UI';font-size:13px;color:$fg;}
QMainWindow,QWidget#base,QDialog {background:$base;}
QWidget#top,QWidget#rail,QWidget#panel,QWidget#metricStrip,QWidget#footer {background:$surface;}
QWidget#top {border-bottom:1px solid $line;}
QWidget#rail,QWidget#panel {border:1px solid $line;border-radius:8px;}
QWidget#metricStrip {border:1px solid $line;border-radius:6px;}
QWidget#footer {border-top:1px solid $line;}
QLabel#brand {font-family:'Segoe UI';font-size:20px;font-weight:700;color:$activefg;}
QLabel#heading {font-size:17px;font-weight:700;}
QLabel#section {font-size:12px;font-weight:700;color:$muted;}
QLabel#muted,QLabel#zoom {color:$muted;font-size:12px;}
QLabel#badge {color:$activefg;background:$active;border-radius:5px;padding:4px 7px;font-size:11px;font-weight:600;}
QLabel#num {font-family:'Segoe UI';font-size:17px;font-weight:700;color:$fg;}
QLabel#metricCaption {color:$muted;font-size:11px;}
QLabel[phaseState="pending"] {color:$muted;background:$subtle;border:1px solid $line;}
QLabel[phaseState="running"] {color:$running;background:$runningbg;border:1px solid $running;}
QLabel[phaseState="passed"] {color:$good;background:$goodbg;border:1px solid $good;}
QLabel[phaseState="needs_review"] {color:$warn;background:$warnbg;border:1px solid $warn;}
QLabel[phaseState="blocked"] {color:$bad;background:$badbg;border:1px solid $bad;}
QLabel[phaseState] {padding:4px 6px;border-radius:5px;font-size:11px;font-weight:600;}
QLabel[layerKind="top"] {color:$top;}
QLabel[layerKind="bottom"] {color:$bottom;}
QLabel[layerKind="inner"] {color:$inner;}
QCheckBox[areaKind="pour"] {color:$pour;font-weight:600;}
QCheckBox[areaKind="cached"] {color:$cached;font-weight:600;}
QCheckBox[areaKind="fill"] {color:$fill;font-weight:600;}
QCheckBox[areaKind="keepout"] {color:$keepout;font-weight:600;}
QLineEdit,QComboBox,QPlainTextEdit {background:$input;border:1px solid $line;border-radius:5px;padding:5px 7px;selection-background-color:$accent;selection-color:$onaccent;}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus {border:1px solid $accent;}
QComboBox::drop-down {border:0;width:20px;}
QComboBox {padding-right:18px;}
QComboBox QAbstractItemView {background:$surface;color:$fg;selection-background-color:$active;selection-color:$activefg;outline:0;border:1px solid $line;}
QPushButton,QToolButton {background:$surface;border:1px solid $line;border-radius:5px;padding:5px 9px;font-weight:600;}
QPushButton:hover,QToolButton:hover {background:$hover;border-color:$accent;}
QPushButton:checked,QToolButton:checked {background:$active;color:$activefg;border-color:$accent;}
QPushButton#primary {background:$accent;color:$onaccent;border:1px solid $accent;font-weight:700;padding:7px 11px;}
QPushButton#primary:hover {background:$activefg;color:$surface;}
QPushButton:disabled,QToolButton:disabled {color:$disabled;background:$subtle;border-color:$line;}
QTreeWidget,QTableWidget {background:$surface;border:0;outline:none;alternate-background-color:$subtle;selection-background-color:$active;selection-color:$activefg;}
QTreeWidget::item {padding:4px;border-radius:3px;}
QTreeWidget::item:selected {background:$active;color:$activefg;font-weight:600;}
QTreeWidget::item:hover {background:$hover;}
QHeaderView::section {background:$header;color:$muted;padding:6px;border:0;border-bottom:1px solid $line;font-weight:700;}
QTabWidget::pane {border:1px solid $line;border-radius:5px;background:$surface;top:-1px;}
QTabBar::tab {background:$surface;padding:6px 10px;color:$muted;border-bottom:2px solid $surface;}
QTabBar::tab:selected {color:$activefg;font-weight:700;border-bottom:2px solid $accent;}
QScrollArea,QGraphicsView {border:0;background:transparent;}
QScrollBar:vertical {border:0;background:$subtle;width:9px;}
QScrollBar:horizontal {border:0;background:$subtle;height:9px;}
QScrollBar::handle:vertical,QScrollBar::handle:horizontal {background:$scroll;border-radius:4px;min-height:22px;min-width:22px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QSplitter::handle {background:$base;}
QSplitter::handle:hover {background:$accent;}
QCheckBox {spacing:6px;padding:2px;}
QMenu {background:$surface;color:$fg;border:1px solid $line;padding:4px;}
QMenu::item {padding:6px 24px 6px 10px;}
QMenu::item:selected {background:$active;color:$activefg;}
QToolTip {background:$surface;color:$fg;border:1px solid $line;padding:5px;}
QProgressBar {background:$subtle;border:1px solid $line;border-radius:5px;text-align:center;}
QProgressBar::chunk {background:$accent;border-radius:4px;}
""")

def stylesheet(name="light"):
    return _QSS.substitute(PALETTES.get(name,PALETTES["light"]))

STAGES=(("preflight","原生核对"),("layout","功能布局"),("route","关键布线"),
        ("copper","铺铜"),("finish","丝印泪滴"),("release","制造验收"))
STAGE_TEXT={"pending":"未开始","running":"进行中","passed":"阶段通过","needs_review":"待复核","blocked":"阻塞"}
ISSUES=(
    ("unverified connector/structure type","缺少已验证的连接器结构与装配证据"),
    ("device footprint fallback","器件实际封装绑定待独立核对"),
    ("passive functional ownership requires review for","无源器件功能归属需复核"),
    ("no acceptable critical-first candidate; all-at-once is comparison only","关键网优先布线未找到合格方案；整体一次布线仅作对照"),
    ("foreign tracks cross physical two-pad gap","异网走线穿越两焊盘间隙"),
    ("incomplete nets","仍有未连通网络"),
    ("installed PCB skill board_preflight detected foreign tracks in two-pad gap","PCB Skill 检出异网穿过焊盘间隙"),
    ("move or align implicated two-pad components to create an alternate route channel outside their inter-pad corridor; do not route unrelated copper across the soldering gap","调整或对齐涉及的双焊盘器件，预留外侧走线通道，不让异网穿过焊盘间隙。"),
    ("group unconnected-net endpoint refs and increase adjacent route-channel width using requested trace width plus clearance; preserve connector and critical chain constraints","按未连通网的端点重新分组，扩大满足线宽与间距的通道，保留连接器和关键回路约束。"),
    ("choose one independent larger or differently oriented legal layout candidate; compare real route metrics again, retain old attempt and reject incomplete geometry","另选一个更宽松或朝向不同的合法摆位，在独立副本重新试走并保留失败证据。")
)
def issue_text(value):
    text=str(value)
    for original,translated in ISSUES:
        if text.startswith(original):
            return translated+text[len(original):]
    return text

def coord(value):
    if isinstance(value,(list,tuple)):
        return " / ".join(f"{x:.2f}" if type(x) in (float,int) else str(x) for x in value)
    return str(value or "—")


def ensure_system_fonts():
    # Windows system fonts, loaded only when Qt cannot enumerate the required faces
    # (e.g. isolated high-DPI or headless test). No new font dependency or copied asset.
    import os,sys
    from pathlib import Path
    from PyQt6.QtGui import QFontDatabase
    if sys.platform=="win32":
        fonts=set(QFontDatabase.families())
        if not {"Microsoft YaHei UI","Segoe UI"}<=fonts:
            root=Path(os.environ.get("WINDIR",r"C:\Windows"))/"Fonts"
            for file in ("msyh.ttc","msyhbd.ttc","segoeui.ttf","segoeuib.ttf"):
                path=root/file
                if path.is_file():QFontDatabase.addApplicationFont(str(path))
