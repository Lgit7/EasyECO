# EasyECO · PCB 工程修改、验证与本地设计助手

当前源码入口位于 **app/**。仓库根目录的早期 CLI、测试、构建脚本和历史验证文档仍保留以供兼容和回溯；它们不是新版的完整构建入口。

## 当前源码版（Windows）

软件回归使用 Windows x64 / Python 3.14.2 / PyQt6 6.11.0 / NumPy 2.3.5 / Shapely 2.1.2 环境。

    python -m pip install -r requirements.txt
    python app/desktop.py
    python app/easyeco.py --help
    python app/easyeco.py inspect app/examples/pair/pair.eprj3

[新版桌面使用指南](app/DESKTOP.md) · [完整 PCB 流程](app/FULL-SKILL.md) · [Dot 本地任务交接与自动优化](app/DOT-HANDOFF.md) · [工作台](app/WORKBENCH.md)

### 已完成的源码能力

- 原生工程预览、工程分析、器件/焊盘/网络/走线交互选择、铺铜与禁止区域显示、工程旁输出独立副本；兼容已有工程格式的导入路径和失败保护。
- 原生预检、功能簇布局、关键网与实际试布、原生铺铜、丝印/泪滴检查、制造层验收阶段，保留实际验收证据及阻断条件。指定路径、本地路径规划、混合与传统布线按实际可用依赖运行。
- 安全 ECO 等效资格检查、逐对象差异、版本和证据绑定。AI 建议不是执行授权或制造验收。
- API、受支持的官方账户任务及用户手动发出的 Dot 本地文件任务。未经确认不向外部服务发送工程数据，不读取或分享账号凭据。
- Dot 单次及历史有限返工协议仍支持；新自动优化模式依据真实反馈自动修订，保留单个请求期限、心跳及源绑定。无新几何、连续无实质改善、回执错误、超时、取消、工程或范围变化均停止。不会为重复回执消费重新布线，未通过候选只读查看。
- 本地布局布线联合优化：按实际网表识别 buck/LDO 候选及关键端点，使用已授权并绑定的本地样板几何与独立图面回执，检查关键去回路径和同封装电容分组。原生局部功率铺铜、层别禁止区域、重铺及同版 CAM 核验；丝印与泪滴须有真实铜层/DRC 证据。按可返工几何、工程阻塞和证据阻塞分类返回实际失败，保留较优候选。不能以几何宽铜代替电流、温升、磁性和器件资料，也不保证任意工程自动制造放行。
- 公共源码版只保留脱敏通用样板指导，不包含私人板、图面、项目名、实测日志或自动上传功能。

### 本次公开源码回归

129 项可离线复现的软件用例通过，覆盖合成协议、Qt 自动模式、闭环停止与保留候选、功率拓扑、铜颈/泪滴几何、实际解析合成 Gerber 与钻孔的物理连通图、严格槽孔匹配等；另有两个 CLI 帮助入口。使用真实电源板的独立本地诊断已走过六个完整流程阶段，但仍有工程及独立验收阻塞，并非制造放行。此仓库不含该工程、私有样板、实际图面、诊断日志或签核回执。公开测试中的模型/原生阶段模拟仅检查软件流程，不能证明真实 PCB 通过。运行 tests/ 中各测试脚本（除 test_finish_exec.py 外，均可传入 --app app），LocalGrid 层限制测试要求先编译下文 C# 源码。

### 用户自行准备的依赖

基础解析、合成示例、界面与适用的工程检查可从源码运行。完整原生流程要求用户自行安装兼容的嘉立创 EDA 专业版及官方 lceda-pro CLI，且具有实际工程、元件封装、技能与运行环境。缺失必需文件、CLI 或校验会产生错误/阻断，不能当作通过。

本仓库仅附自研通用 PCB 审查脚本与简化公开规则。第三方 [pcb](https://github.com/daishuge/pcb-skill/blob/main/LICENSE)、[pcb-lint](https://github.com/sheares/easyeda-mcp-fix/blob/main/LICENSE) 上游采用 MIT；它们及其脚本本次不随源码再分发，使用前须自行从合法兼容来源取得并保留原许可声明，分别安装到仓库的 skills/pcb/、skills/pcb-lint/。完整布局与传统布线需要 pcb/scripts/placement/ 和 pcb/scripts/routing/ 的兼容接口。传统或混合 Freerouting 路径还需用户自行取得兼容的 Freerouting 2.5.0 与 Java，按程序要求准备 tools/freerouting-2.5.0.jar 和 tools/java/bin/java.exe；不得绕过版本及几何门禁。

本地路径规划的自研 C# 源文件为 app/LocalGrid.cs，本仓库不包含其编译后的可执行文件。Windows .NET Framework 4.x C# 编译器可在仓库根目录执行：

    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /optimize+ /platform:x64 /out:app\LocalGrid.exe app\LocalGrid.cs

如使用其他兼容编译环境，请安装 Microsoft 官方开发工具，并将构建产物命名为 app/LocalGrid.exe。未构建时本地栅格布线不能执行。旧版 build_desktop.py 仅对应仓库根目录的早期客户端，不支持当前新版 app 构建，也不应作为新版打包命令；此提交只提供源码及公开示例，不包含 Windows 分发包、解释器、Qt DLL、Java 或 Freerouting 二进制。

### 权利与验证边界

PyQt6 由 Riverbank 依 GPLv3 或商业授权提供，Qt 的授权与 PyQt6 不同；NumPy、Shapely、Freerouting、Java 及 EDA 工具各有独立许可。安装或再分发须遵从各组件的实际许可文件及对应源代码义务。本次源码公开不表示已取得商业授权、第三方再分发许可或完成整体授权审核。

软件测试、合成场景和局部真实原生检查不等于整板自主设计成功。真实外部 AI、复杂整板布通、全部泪滴与制造级验收仍须按各工程的实际证据验证。任何缺失报告或未通过步骤都不能伪造成通过。

---

## 历史版本资料和示例（旧根目录入口）

以下保留早期公开 README 内容以方便对照；其中命令、旧构建说明及历史数据**不是当前 app 的操作或制造验收保证**。


# EasyECO — 基于工程语义理解与自动回归验证的硬件智能改版 Agent

嘉立创 EDA AI 生态热身赛 · AI Agent 赛道

EasyECO 将自然语言需求转为可审查的变更计划，在嘉立创 EDA 专业版工程副本中执行修改，逐项核对原理图、PCB 和 BOM。原始工程保持不变。

## Windows 桌面客户端

[桌面使用指南](DESKTOP.md) · 运行 `python desktop.py`，或在 Windows 上使用 `python build_desktop.py 新目录` 构建本地便携包，双击 EasyECO.exe。客户端使用 PyQt6，工程引擎依旧可独立运行。通过侧栏搜索 30 个操作，预览走线、筛查候选、生成副本和回看报告。中文快捷指令只填表，复杂任务规划仍通过 Agent Skill。

## 当前验证结果

| 真实工程 | 验证范围 | 结果 |
|---|---|---|
| 三页原理图，73 个器件 | 器件关联修复、局部布局、双焊盘布线 | 267 个引脚匹配，未连接记录由 267 降至 265 |
| 四页原理图，四层 PCB | 逐脚不连接标记、器件属性同步、线宽修改及重铺铜 | 197 个引脚匹配，重开后 PCB DRC 为 0 |

两套工程的原生网表错误均已消除，仍分别有 12 和 16 条原理图网格告警。验证使用工程现有规则，未做生产签收。仓库保留测试和脱敏结论，私有工程及完整日志仅在本地保存。

使用 Python 3.11+，在仓库根目录运行 `python -m unittest discover`。基础命令只需标准库。原生检查依赖嘉立创 EDA 专业版 CLI，PCB 扩展另需下文列出的本地技能与 Shapely。

## 同封装电阻换料

仅使用工程同一原理图页内已存在的两个电阻。先检查当前和候选供应商料号、封装标识、符号电气端位置、方向、引脚编号与装配状态。以下命令在新副本中将 R3 改用 R2 的型号，保留 R2 和所有焊盘连接。

```sh
python easyeco.py design substitute original/board.eprj3 changed --targets R3 R2 --from-part C25804 --to-part C23162
python easyeco.py bom-diff original/board.eprj3 changed/board.eprj3
```

目标与候选的顺序不可颠倒。只允许目标位号的物料字段变化。程序重开副本并检查两侧原生网表、PCB 图元、BOM 与 DRC 增量。bom-diff 检出预期差异时也返回 1。此例从 10 kΩ 变为 4.7 kΩ，仅验证工程变更流程，不能推断电气等效。未自动核验数据手册、额定功率、容差或工作条件。

## 双焊盘网络绕障验证

在同一份未布线三页工程上，以 6 mil 线宽和 6 mil 间距逐网独立试走，找到候选路径的网络由 2 条增至 12 条，加入有界加权 A* 搜索后达到 26/26。最新一轮选取 11 条网络联合布线，重开后未连接记录由 267 降至 245。消失的 22 条记录逐一匹配目标焊盘，没有新增原生违规。此实验与上表中的单网实验分别从基线开始。

```sh
python route_screen.py repaired/board.eprj3 --width 6 --clearance 6
python easyeco.py design route repaired/board.eprj3 eleven-net --targets GPIO1_PD GPIO2_PD TFT_LED_K BL_COLLECTOR GPIO8_STRAP GPIO15_STRAP TFT_DC TFT_MOSI TFT_SCK VCAP1_ISO VCAP2_ISO --width 6 --clearance 6
```

第一条命令仅在临时副本独立试走，不执行原生检查。第二条按目标顺序联合布线，先试顶层直线和短折线，受阻后切换至 12 mil 和 6 mil 网格，以转弯代价引导搜索，并在连续坐标中复核路径间距，要求每个目标的两个焊盘均消除未连接记录。试走范围限于矩形板框、未旋转顶面器件和已支持的焊盘几何。仍需工程师核对电流、隔离、阻抗及回流。

## 网表修复与局部自动设计

[开发验证记录](DESIGN-REGRESSION.md) · [Agent 操作说明](skills/easyeco/SKILL.md)

```sh
python easyeco.py design repair original/board.eprj3 repaired
python easyeco.py design place repaired/board.eprj3 placed --targets R40 R41 R42 R43 R44 R45
python easyeco.py design route placed/board.eprj3 routed --targets BAT9_FUSED --width 6 --clearance 6
python easyeco.py design width existing/board.eprj3 wider --targets ADC_IN --width 7
```

命令中的位号、网络名和尺寸为实测样例，必须按项目要求替换。每次生成新目录，原工程保持不变。通过只表示本次变更满足局部检查。输出目录内查看 design-review.json，重复改版自动加序号。只读审查仍使用 pcb-review。

## 已布线板局部绕行

```sh
python easyeco.py design reroute existing/board.eprj3 detour --targets TFT_CS_N --segment 31750b0f03554d51 --offset 12 --clearance 6
```

按实际 PCB 中 LINE 的 ID 和网络名指定一段水平或竖直走线。偏移量以 mil 为单位，正值沿起点到终点方向的左法线，负值取反。偏移绝对值至少为线宽，原段长度至少为偏移绝对值的五倍。保留两端、原层和线宽，将中部平移并以 45° 线段连接。拒绝锁定、分组、泪滴引用以及检测到的中间分支。检查其他网络的同层走线和过孔间距，焊盘和铺铜等依赖原生规则复验。重铺铜后逐项比对走线、过孔和泪滴，PCB DRC 须无报项。

### 自动选择绕行侧和折点

```sh
python easyeco.py detour-screen existing/board.eprj3 --offset 12 --clearance 6 --targets TFT_CS_N
python easyeco.py design reroute existing/board.eprj3 auto-copy --targets TFT_CS_N --segment c429c883252a4a53 --offset 12 --auto-side
```

只读筛查可省略 --targets 扫描全板。逐段独立计算 options 和 blocked，列出线段 ID、候选折点、间距或拒绝原因。native_checked 为 false，不能据此判定原生 DRC 通过，也不能直接合并多段结果。

--auto-side 使用正偏移距离，以原段中点为绕行中心，左右两侧最多试 18 种折点组合。按到异网同层走线和过孔的最小边缘间距选优，相同间距优先缩小改动范围。结果中的 offset_mil 带方向。需要指定方向时保留原来的有符号 --offset 用法，不加 --auto-side。仅支持同层直线段，不验证时序、差分等长和回流路径。

### 多网络联合绕行

```sh
python easyeco.py design reroute existing/board.eprj3 joint-copy --targets BOOT_N I2C_SDA --segment 66dda6cb289a4318 358693cc45514fea --offset 48 --auto-side --clearance 6
```

--segment 可传入多个不同的 LINE ID。--targets 必须恰好列出这些线段所属的网络，每个网络列一次。请从当前工程的 detour-screen 结果核对 ID。示例尺寸仅用于回归。

先处理候选较少的线段，逐一检查同层候选之间的边缘间距。冲突时回退重选，找到首个可行组合后统一写入副本、重铺铜并复验。design-review.json 中的 trials 是尝试次数，detours 各项的 rank 是所选路径的单段排名。无解或超过 10000 次尝试时停止，原工程保持不变。

各段生成候选时仍将其他段的原始位置视为障碍，联合检查也要求所选同层线段之间保持间距。暂不适合共享端点的连续折线或需要先腾空其他走线的改版。未找到组合只说明本次有限搜索失败。

### 连续三段走线平移

```sh
python easyeco.py detour-screen existing/board.eprj3 --slide --offset 12 --targets FREEZE_N
python easyeco.py design reroute existing/board.eprj3 shorter --slide --targets FREEZE_N --segment 56e8c9a6f44245f3 85a712c7fc2b45d4 2036d0962be64ac8 --offset 12
python slide_replay.py existing/board.eprj3 --offset 12
```

先按实际工程筛查，按 segments 给出的顺序传入三个 ID。中心段须水平或竖直，两侧须为同网同层同宽的 45° 斜线。正偏移沿中心段起点至终点的左法线，负值反向。保持两外端和三个 LINE ID，禁止与 --auto-side 混用。拒绝分支、锁定、引用、走线折返或塌缩。候选只检查走线和过孔，实际发布需通过原生复验。

仓库中的 slide_replay.py 逐个复制 PCB，按正负两个方向离线试改再还原，比较全部有效 LINE 的 ID 和属性。零候选或还原不一致返回非零。该测试不调用原生 DRC，也不评估电气性能。

### 外层自动换层与电气预算

```sh
python easyeco.py bridge-screen existing/board.eprj3 --targets I2C_SCL --plating-um 20 --max-added-mm 3.2 --max-delta-mohm 3
python easyeco.py design reroute existing/board.eprj3 bridge-copy --bridge --targets I2C_SCL --segment d6d5d84694794c21 --clearance 6 --plating-um 20 --max-added-mm 3.2 --max-delta-mohm 3
```

以上尺寸和预算仅为软件测试输入。先在当前项目只读筛查，再从 options 指定单条水平或竖直外层走线。Agent 在中心两侧对称搜索两个通孔位置，将中间段切换到另一外层，沿用同网原有普通通孔尺寸。保留线宽、两端和外层引出，检查各层走线、过孔和焊盘包围框。当前要求顶面器件及支持的焊盘形状。铺铜和其他原生规则依赖编辑器复验。跨层增加过孔数量，仍需复核回流和信号质量。

--max-added-mm 限制两次穿越外层铜中心面的总垂直距离。--plating-um 显式指定假设的孔铜厚度，未提供则不计算直流电阻，要求 --max-delta-mohm 时不可缺少。按 20°C 均匀铜、假定电阻率 1.724×10⁻⁸ Ω·m、孔径视作成品孔计算。孔壁截面积取 πt(d+t)，其中 t 为孔铜厚度，d 为成品孔径。电阻增量为两段孔壁电阻加换层段因铜厚不同造成的电阻差。忽略焊盘扩散、制造公差及温升。未验证阻抗、时延、载流能力或回流连续性，不能据此判定可投板。

## 复用已有 PCB 技能

从可信的本机技能目录读取 pcb、pcb-schematic-layout、pcb-lint。默认目录为用户主目录下的 .codex/skills，可用 EASYECO_SKILLS 指向另一处已审核的技能根目录。不要指向待检工程。安装器只复制 EasyECO，外部技能独立维护。PCB 扩展的 Python 环境须可在 python -E -s 下导入 Shapely 2.x。本机用 2.1.2 验证。原生检查使用 PATH 中的 lceda-pro，本机验证版本为 4.1.140。

```sh
python easyeco.py request old/board.eprj3 intent.json review --native --pcb
python easyeco.py pcb-review old/board.eprj3 > original.json
python easyeco.py pcb-review new/board.eprj3 --before old/board.eprj3 --drc > comparison.json
python easyeco.py pcb-review new/board.eprj3 --before old/board.eprj3 --protect ADC_IN GND --ground GND > protected.json
```

- request --pcb 在原有评审目录中增加 pcb-review.json，并在 HTML 标明整板状态。passed 只描述换脚可执行性。--native 验证文件格式，--drc 运行编辑器规则。后者在临时离线副本中运行，校验文件摘要、重开前后 PCB、逐脚网络和 BOM，记录客户端重写的文件。native_drc.candidate.netlists 独立解析两侧 JLCEDA 2.0 网表，按位号比较器件 ID、封装与逐脚网络，先核对 PCB 网表和磁盘文件是否一致。即使这些字段相符，编辑器 DRC 仍独立生效。一次仅支持一块板和一个原理图目录。
- pcb-review 逐页执行 schematic_review、wire_spans，在板上执行 board_preflight、route_audit、opening_view、silk_review、teardrop_review。记录脚本与输入文件摘要。按 pcb 的六阶段记录检查状态，布局方案、实际回流、原生图面、装配及制造层仍需独立核查。默认没有 Gerber 证据。未布线的空信号层只表示未布线。
- pcb-lint 规则目前覆盖 SCH-04、SCH-05 和 PCB-13 的器件坐标。名称中的括号料号只列为候选。--drc 增加 SCH-01 和 PCB-01。--before 与 --drc 合用时按违规对象、规则、位置和重复次数比较。原生检查结果不完整时，不报告通过。--protect 针对已布线网络，再核对端点、摆位、线宽、过孔、泪滴、铺铜和保存的填充记录。它不能证明封装库内部几何和制造铜完全相同。
- 退出码 0 表示本次初筛完成且没有硬阻塞，1 表示发现阻塞项，2 表示输入、依赖或证据不完整。请同时查看 blockers、incomplete、stages 和各脚本详细候选。release_ready 始终为 false。完整工程、JSON 明细与原生结果应留在本地。

## 实测与修复

[PCB 技能集成与真实工程复验](PCB-REGRESSION.md) 覆盖三页换脚、四页布线审查、受保护线宽负例和器件 ID 对照实验。首轮两块板均有原生网表错误，后续修复见开发验证记录。
- [独立模型推理与执行证据](evidence/agent-29b913d/README.md)。GPT-6 Luna 和本地路由报告的 DeepSeek V4 Flash 各在新会话独立解析五条需求，决策经工具执行均为 5/5。第二条路由的上游厂商未独立确认。
- [真实工程严格复验摘要](evidence/native-4.1.140.json)。在独立目录恢复缺失字段及原始图框图片，四个文档由 34 项错误、3 项警告降至 0 错误、0 警告。随后严格模式完成一次换脚，复验 267 个脚号网络，物料无差异。仍有 4 项跨文档引用信息提示。未作电气、生产或实物性能结论。

## 用 Codex 处理自然语言需求

将 EasyECO 技能安装到指定工作区的技能目录。示例在仓库根目录运行。已存在的同名技能不会被覆盖，重新加载宿主后使用。

```sh
python install_skill.py .agents/skills
```

示例请求：“使用 $easyeco 查看 examples/pair/pair.eprj3，把 J1 的 TX 和 GND 交换，U1 保持原样。只在临时副本演示，给我复验结果。”

自然语言由 Agent 宿主理解。程序接收有边界的 JSON 意图，拒绝未知字段、矛盾的保护条件、脚号歧义和原始接法不符。项目路径、输出目录、是否允许写入都由命令行单独指定。配置见 [技能说明](skills/easyeco/SKILL.md)。

```sh
python easyeco.py request examples/pair/pair.eprj3 examples/intent.json review-J1
python easyeco.py apply examples/pair/pair.eprj3 review-J1/proposal.json candidate-J1 --preview
python easyeco.py verify examples/pair/pair.eprj3 candidate-J1/pair.eprj3 review-J1/proposal.json
```

request 不修改源工程，输出中文 review.html、components.csv、预检和意图记录。只有通过预检才生成 proposal.json。真实项目可追加 --native 检查原始文件。命令行和 JSON 不直接发起模型请求。

### 复现五个决策案例

```sh
python replay.py examples/agent/reference.json
python replay.py examples/agent/reference.json --skill .agents/skills/easyeco
```

分别验证仓库代码和已安装技能。覆盖正常换脚、保护冲突、初始接法错误、不存在的脚号、只读跨页查询。结果包含逐案证据、任务与决策文件摘要。参考决策用于测试工具链，不计作模型实测。

评估新模型时只给宿主 [五条需求](examples/agent/tasks.json)、合成工程和技能说明。让宿主返回以任务 ID 为键的 JSON，每项为请求意图，查询用 action=impact、target、net。即使存在冲突也保留原始约束交给校验器。独立保存原始回答，使用 replay.py 读取决策文件。按 [记录模板](model-runs.csv) 附厂商、模型实际版本、提交号和证据。不要把私有工程或凭据放进实验文件。

## 只读预检和物料核对

[下载离线预检样例](examples/preview.html) 后用浏览器打开。先用下节的 plan 生成计划。preflight 只读检查目标器件、受影响网络、拟修改行号和阻塞原因。默认输出 JSON，--html 生成不依赖网络的中文报告，--native 用官方 CLI 严格检查原工程的所有原理图页和 PCB 文件。预检遇到阻塞会返回 1，仍可查看报告。原生检查与离线检查的覆盖范围不同。

工程计划 v2 保存索引、原理图、PCB、ecfg、evar 文件的字节摘要。任一文件新增、删除或变化后都要重新生成并审核计划。旧版和单独 PCB 计划仍可用于只读比较，命令行 apply 要求 v2 工程计划。请在工程目录之外保存报告和计划。

```sh
python easyeco.py bom examples/pair/pair.eprj3
python easyeco.py bom examples/pair/pair.eprj3 --csv > components.csv
python easyeco.py bom-diff examples/pair/pair.eprj3 preview-J1/pair.eprj3
```

最后一条在下一节生成预览副本后运行，预期输出 {}，发现差异返回 1。每个位号一行，原理图实例的非空字段优先，缺值时尝试嵌入 DEVICE 元数据。保留 DNP 和 BOM 标记供人工判断。缺失厂商型号和供应商料号会在 JSON 中列出，不从名称猜测，不代表采购清单。verify 同时拦截意外物料变化。若终端重定向导致编码异常，请使用 PowerShell 7.4+。

本机抽查一份未布线工程，73 个位号均有器件名，无独立厂商型号字段。全工程原生预检覆盖 4 个文件，共 34 个既有错误。其中改版涉及的两个文件合计 10 个错误。另一份已布线工程预检统计 1031 条相关图元记录，291 条与计划涉及网络同名，629 条属于其他网络，111 条无明确网名。按网名统计不等价于几何连通性分析，写入仍会拒绝已有布线。

## 自动换脚与回滚

仅适用于同封装、脚号集合不变、未布线的单板工程。先保存关闭工程，把索引及其配套文件放在独立目录中。整个目录将被复制，请勿混入其他项目或密钥。输出必须是原目录之外的新目录，父目录须存在。

以下演示使用不完整的合成记录，只可用于离线预览。请在仓库根目录用 PowerShell 7 或 UTF-8 shell 运行，每次选择未占用的输出名。

```sh
python easyeco.py plan examples/pair/pair.eprj3 J1 examples/map.json > proposal.json
python easyeco.py preflight examples/pair/pair.eprj3 proposal.json --html > review.html
python easyeco.py apply examples/pair/pair.eprj3 proposal.json preview-J1 --preview
python easyeco.py verify examples/pair/pair.eprj3 preview-J1/pair.eprj3 proposal.json
```

预期 J1.1 变为 TX，J1.2 变为 GND，U1 保持原样。输出目录的 easyeco-report.json 包含计划、前后文件摘要、复验结果和 preview 标记。重复指定同一目录将拒绝执行。后续改版保留已有报告，按序号新建报告。请勿将含私人数据的输出加入 Git。

真实工程请独立核对封装、数据手册、引脚定义和换脚表，在 PATH 上准备 lceda-pro。以下路径是占位示例。

```sh
python easyeco.py plan RevA/board.eprj3 J1 pins.json > proposal.json
python easyeco.py preflight RevA/board.eprj3 proposal.json --native
python easyeco.py apply RevA/board.eprj3 proposal.json RevB
```

- 工具重新计算计划，仅改动目标独立轴向短线的 NET 和对应 PCB 的 PAD_NET。要求符号单元精确匹配、每脚单焊盘。锁定、共线、交叠、已知铜图元等会保守拒绝。未实现通用拓扑求解或自动重新布线。
- 在输出父目录暂存完整副本，重读验证，再对两个修改文件调用 lceda-pro format validate。进程退出码、外层 ok、内层 value.ok 和错误计数必须全部通过。源文件摘要或副本内容异常均阻止发布。仅最终一步原子改名，不覆盖已有工程。
- 返回 0 表示所选模式成功，1 表示联合验证或原生格式检查拒绝，2 表示输入、范围或执行错误。正常异常路径清理暂存副本，原件从未写入。断电或强杀可能遗留 .easyeco-* 临时目录。回滚不撤销其他进程的编辑。
- --preview 跳过原生格式检查，只供离线审查。严格模式也不替代编辑器重开、ERC、DRC、铜连接与实物测试。当前在 Windows 验证，其他平台的无覆盖改名尚未实测。

本机非公开未布线工程实测：交换一个双脚开关的网络后，预览副本 3 页、73 个器件、267 个引脚网络一致，53 个非目标符号使用单单元推断。官方 CLI 4.1.140 对原版和候选的两份文件分别报 5 项 PCB 错误及 5 项原理图错误（含缺失必填字段和图片引用）。严格模式拒绝发布，暂存目录已清除，原工程文件摘要未变。该次为修复前的负向测试。修复后严格模式已通过。

## 三分钟复现

在仓库根目录运行。Windows 建议 PowerShell 7，避免旧版重定向默认生成 UTF-16 文件。

```sh
python -m unittest -v
python easyeco.py inspect examples/before.epcb2
python easyeco.py plan examples/before.epcb2 J1 examples/map.json > proposal.json
python easyeco.py check examples/before.epcb2 examples/after.epcb2 proposal.json
python easyeco.py check examples/before.epcb2 examples/miswire.epcb2 proposal.json
python easyeco.py check examples/before.epcb2 examples/moved.epcb2 proposal.json
```

样例为自行构造的最小记录片段，供解析器测试，不能直接送厂或用作完整 EDA 工程。映射表以旧脚号为键、新脚号为值，均用字符串。示例将 J1 的 GND 从脚 1 移到脚 2、TX 从脚 2 移到脚 1。计划列出同网端点 U1.1 和 U1.2，供人工核对。请独立审核并保存计划，基线摘要用于检测选错版本，不能证明计划已经授权。

|候选输入|预期结果|退出码|
|---|---|---|
|after.epcb2|指定字段符合计划|0|
|miswire.epcb2|脚 2 错接 TX，报告 pin map: J1|1|
|moved.epcb2|U1 横坐标变化，报告 locked: U1|1|

缺文件、歧义、换脚表冲突、基线不匹配等输入错误返回 2。可用 examples/plan.json 对照生成结果。

## 接入真实工程

把上述文件参数替换为已保存工程的 .eprj3 索引文件，工具在同级 pcb 目录定位唯一 .epcb2。多板工程须明确传入目标 .epcb2。先 inspect 查看实际位号和脚号。计划要求目标所有已读脚号都有命名网络和唯一去向，暂不处理增删脚及 NC。工程快照和报告可能含敏感信息，建议放入被忽略的 .local 目录。

- 比较目标的已记录焊盘网络、位置、角度和层，其他器件还比较封装属性和已记录焊盘网络。允许目标封装变化，尚未验证其机械兼容性。
- 对 LINE、VIA、ARC、POLY、POUR、TEARDROP、REGION 全量比较，任何变化均需人工复核，包括合理的局部重新布线。
- 不解析封装库来证明焊盘完整性，不验证实际铜连接。check 只读。apply 的修改范围见下文。不会更新 BOM 或自动执行电气检查。通过仅代表已覆盖字段符合计划。
- 本机另用一份非公开工程做只读抽查，读出 42 个器件、137 个脚号映射、1032 条选定几何记录。在内存中注入换脚和未换脚两种结果，分别放行和拦截。未改写原工程。

## 可选的本机 EDA 自检

安装嘉立创 EDA 专业版并将 lceda-pro 加入 PATH，打开编辑器后运行 python doctor.py。未连接、版本不一致或结果通道不可用时返回非零。[官方 CLI Skill](https://github.com/easyeda/easyeda-cli-skill) 独立安装，开发基线为 0bbcd31e0903db6b4ca2db35129d8a68fea27bb0。

[目标验收表](ACCEPTANCE.md) · [立项草稿](PROPOSAL.md) · [模型记录模板](model-runs.csv)

## 跨页网络检查与影响清单

```sh
python easyeco.py audit examples/pair/pair.eprj3
python easyeco.py impact examples/pair/pair.eprj3 J1
```

两页合成记录预期匹配 4 个脚号，J1.1 对应 U1.1（GND），J1.2 对应 U1.2（TX）。可在副本中将 J1.esch2 的 TX 标签改成 RX，audit 应以退出码 1 报告 J1.2 的原理图值 RX 和 PCB 值 TX。该目录仅为解析器夹具。

audit 从 sch 下各页嵌入的 SYMBOL 读取脚号及坐标，按实例位置与直角旋转找出明确标有 NET 的导线端点，再按位号、脚号对照 PCB。impact 按同名标签汇总直接关联的脚号与图页，保留整板问题。两条命令均只读。输出中 passed 只表示所覆盖的字段相符。

本机四页工程抽查中，42 个位号和 137 个引脚网络名匹配。25 个实例的 partId 与符号中唯一一组引脚的 partId 不同，按唯一组匹配，详见 single_part_fallback 标记。多组不做该推断。

限制包括单板、平坦命名空间、同名标签视为同一网络、按页读取嵌入符号。只读核对支持直角旋转后的水平镜像。非直角、无标签、只接到线段中部或无可比 PCB 网络的引脚可能返回 unresolved。多单元重复位号会拒绝解析。工具未计算分层网络、电气连通性或间接影响。请结合 EDA 原生网表复核。

## 联合验收

运行 `python demo.py` 在临时目录生成四组独立的合成记录，逐行输出 JSON。两端都按计划换脚时 both 通过。仅改 PCB、仅改原理图、两端均保持旧接法时 pcb_only、sch_only、unchanged 都被拒绝。临时目录自动清理，脚本只处理仓库内的固定样例。

对已保存的单板工程副本可执行以下命令。请在检查期间停止编辑并保持文件稳定。

```sh
python easyeco.py plan old/board.eprj3 J1 examples/map.json > proposal.json
python easyeco.py verify old/board.eprj3 new/board.eprj3 proposal.json
```

示例映射只适用于要互换 1、2 脚的双脚器件。verify 联合核对原版与新版的跨文档一致性、PCB 回归结果、目标原理图脚号、其他位号的已提取信息。当前联合模式要求目标封装保持不变，并保留单单元推断标记供人工复核。修改封装须另行审查。通过不表示物理布线或器件选型已验证。单板 v1 计划的摘要只覆盖所提取的 PCB 字段，原理图比较不含图形位置和导线形状。

## 全工程原生格式差异

```sh
python diagnose.py RevA/board.eprj3 RevB/board.eprj3 > native-diff.json
```

需要 PATH 中的 lceda-pro。只读对照两个独立目录中同路径的所有 .esch2 和 .epcb2，逐项区分新出现、保留和消失的原生格式诊断。对象 ID、字段、问题类型和消息参与比较，忽略字节偏移，重复问题保留次数。文档集合不一致、文件在检查期间变化、诊断截断或原生状态矛盾会返回 2。新版仍有任何格式错误返回 1，即使新增数量为零。没有错误时返回 0。此工具不会放宽 apply 的严格门槛，也不执行 ERC 或 DRC。

使用 4.1.140 对本机三页未布线项目的独立副本与换脚预览逐文件复验。四份文件错误数分别为 5、9、15、5，换脚前后均为 34，新增和消失的诊断均为 0。两份文件发生编辑，基线副本内容未变。这组历史数据对应修复前的工程。


## 原生格式修复

```sh
python repair_format.py RevA/board.eprj3 repaired --assets library/page.esch2
python diagnose.py RevA/board.eprj3 repaired/board.eprj3
```

工具在新目录处理一份完整工程副本。--assets 指定有权使用的本地文档，可重复指定。仅取内容 SHA-256 与缺失引用完全一致的图片数据，不复制来源工程的电路。没有缺图时可省略。不要对未受信任的文件执行此操作。

只补官方诊断明确缺失的字段：TEXT.strikeout=false、PREFERENCE.preferenceConfig 为空字符串、PRIMITIVE.display=true。缺失 SCH_PAGE 画布时按原点 (0,0)、Y 轴向上补入默认配置。不会覆盖已有值。新错误、诊断截断、缺少对应图片、已有 BLOB 容器需要合并、网络或物料变化都会阻止发布。运行前须核对上述默认显示设置是否适用。仅验证格式和已提取的设计字段，仍需人工核对实际视觉效果。


### Rail copper and physical PTH diagnostic update

- Same-net, same-layer rail-copper replacement is restricted to proven fresh routed geometry; pad entries, sensitive nets and locked/owned geometry remain protected. Candidate/re-pour evidence is bound to the exact PCB and native/CAM artifacts; unsuccessful changes are restored before a fresh re-pour and independent comparison.
- Physical PTH clearance attribution preserves the original uncovered-return denominator. Geometry diagnostics do not establish current capacity, return impedance, thermal behavior or manufacturing acceptance.
- The frozen local candidate passed 139 existing software tests and 29 new tests (21 portable synthetic regressions are included here; eight require private local fixtures and are not distributed). Two actual local-board copper-stage replays independently confirmed mapped pad connectivity, no mapped shorts/splits, and native DRC/ratlines zero; both remain **needs_review**, not manufacturing approval. No private reference projects, images, records or manufacturing artifacts are distributed.

#### #嘉立创EDA AI生态热身赛 — reproducible policy-scope regression

Baseline: commit `aed75c0` (rail-copper and return diagnostics). Run `python -B tests/test_pipeline_mock.py --app app` after installing repository requirements. The added synthetic positive fixture reproduces a stage-policy rejection with an unchanged JSON coordinate scope represented by Python tuples; the negative fixture changes a coordinate and must still be rejected. Expected: 11 tests pass; the stage remains blocked where the fixture says blocked, and no release authorization is generated. The original failing behavior was also reproduced on an actual local two-rail routing/copper candidate with exact artifact binding; that private project and evidence are not distributed. This change does not change copper or release thresholds.

#### Exact offset-round plated holes — independent change

Run `python -B tests/test_offset_round.py`, `python -B tests/test_cam_graph.py --app app`, and `python -B tests/test_finish_exec.py`. Expected: 15 synthetic offset checks, 8 CAM graph tests and 10 finish geometry tests pass. The adapter accepts only a uniquely matched actual drill at the transformed native offset with verified round plated dimensions and complete annulus on both mapped copper layers. Bottom-mirrored offsets, shaped or ambiguous holes, and mixed slot/offset release profiles remain unsupported. Offset contacts are excluded from the old centered-PTH gap attribution; raw uncovered projection is never reduced. Independent local physical CAM diagnostics of one 23-pad board passed, and three deliberate archive tamper cases were rejected in both copper and release CAM graphs; private project and archives are not distributed. Native API acceptance, electrical return, thermal and manufacturing approval are not inferred.

#### Coupled layout, power-bank and route feedback — validated foundation, not optimized boards

This checkpoint adds prospective multi-channel and compact anchor-bank geometry, actual-route-aware bank promotion, and measured joint ranking of layout/routing/copper evidence. The placement-time bank is a proposal, never actual copper or a current rating. Unproven physical evidence is ranked categorically before numeric quality; raw reference-plane gaps remain intact; exact duplicate completed layout+route plans are not executed again. The fixed comparison outlines, native clearance rules and manufacturing gates are not relaxed for these measurements.

Reproduce the isolated software checks (after installing requirements):

```text
python -B tests/test_joint_quality.py
python -B tests/test_power_bank_preflight.py
python -B tests/test_power_bank_realization.py
python -B tests/test_power_bank_route_alignment.py
python -B tests/test_joint_entry.py --app app
python -B tests/test_pipeline_mock.py --app app
```

Expected: 9 + 7 + 6 + 4 + 4 + 11 = 41 targeted synthetic checks pass. The independent frozen local application had 112 files matching the QA snapshot and 35 test/CLI invocations exiting zero (182 previous/new public checks; additional internal and independent checks include overlapping cases and are not summed as distinct public coverage).

Actual local same-source design comparisons (straight LINE length, not total copper path length/capacity):

| Case category | Shared outline area | Independently refined Skill reference | Agent candidate | Outcome |
|---|---:|---:|---:|---|
| DCDC conversion | 1408 mm² | 53.207 mm | 461.598 mm | blocked; second round same bound layout+route stopped before duplicate native writes |
| Split rail distribution | 1024 mm² | 22.318 mm | 126.406 mm | needs review; 6 substituted tracks independently reverified in final CAM without reducing raw gaps |
| Low-voltage switched-load | 832 mm² | 35.993 mm | 109.710 mm | needs review; second fully evidenced round worsened to 124.159 mm, retaining round 1 |

Both completed low-voltage switched-load rounds were inspected; a partial third local layout was stopped without a third native route/copper/finish/release operation. The stop record is separate from the original flow manifest. Native PCB DRC and ratlines were zero, and same-revision mapped CAM graphs found no shorts/splits/orphan copper in the reported best candidates; this does **not** establish functional design aesthetics, return impedance, current capacity, thermal behavior, silk/assembly suitability, or release readiness. All three Agent outcomes remain below the independently refined Skill references in line-length quality. Earlier larger DCDC automatic drafts were deliberately compared at the same board boundary, rather than enlarging the board to improve results. Further topology-specific optimization experiments not integrated into this frozen checkpoint are not advertised as implemented features. Private reference boards, images, source projects and native reports are not distributed.

#### Captured copper geometry repeat guard

Run `python -B tests/test_workflow_repeat_guard.py` and `python -B tests/test_pipeline_mock.py --app app`. The 12 synthetic capture/negative fixtures and 11 mock control-flow cases must pass. The guard can skip repeated native writes only when the physical layout and bound paths, physical pad identity, complete input policy, route/copper engine files, candidate native bindings, actual Gerber archive and every member hash/size all match an earlier **captured** copper geometry failure. Missing compiler files disable the optional skip rather than blocking the workflow; changed policy/geometry/engine must take the normal path. The historical local 41-pad passive interface comparison had two genuinely repeated copper geometry failures at the same 888 mm² outline (Agent 117.992 mm / 51 lines; independently refined reference 112.555 mm / 18 lines). The original two rounds were actually executed; the revised guard was independently tested against their captured records to identify duplicate work, not to rewrite history or grant a pass. No private archive, project or signed manufacturing evidence is distributed.


### Fixed mechanical geometry in the layout and routing stages

- The narrow supported geometry is an explicit locked round non-plated hole with matching locked rectangular copper keepouts on both outer copper layers, an unchanged rectangular board outline, and an optional mechanically locked sensor axis bound to an actual reference, footprint, center, tolerance and clearance radius. Unsupported shapes are not silently accepted. Added or altered protected native objects are rejected; existing-area copper regeneration is not enabled by this change.
- The duplicate-copper-trial guard now includes the mechanical helper in its engine fingerprint. A missing helper or a changed helper cannot authorize reusing the old blocker.
- Portable verification: `python tests/test_static_mechanical.py` (8 synthetic tests), `python tests/test_workflow_repeat_guard.py` (13 synthetic tests), `python tests/test_pipeline_mock.py --app app` (11 synthetic tests). The integrated pre-hash-dependency snapshot also passed all 37 regression invocations; those include overlapping suites and are not 37 independent boards.
- A real local 40 x 32 mm sensor fixture passed native baseline preflight, preserved the locked center axis and all four 2.7 mm NPTHs and eight original paired keepout regions, and reached a successful route stage (63 lines and eight vias, minimum full-width route clearance to the four keepout rectangles about 3.903 mm). Layout remains **needs_review** for insufficient distinct viable alternatives; the copper stage still blocks on existing shapes requiring explicit polygon review. The separately captured same-source manual route had native ERC/DRC/ratlines zero, but raw Gerber contains NPTH circular flashes (about 22.893 mm² disconnected raw copper per layer). Subtracting the nominal, actually exported matching drill disks leaves no computed residue in those rectangles; drilling tolerance and manufacturing/ground/copper acceptance are explicitly not established. No actual project, private reference, CAM, imagery or acceptance evidence is distributed.


### Native Import Changes diagnostics (read-only)

- When an actual native PCB DRC finding is `Netlist Error` / `Import Changes`, the report can show the observed differences in native component property fields and pin records. Observation is restricted to a fresh paired native connectivity receipt, exact export hashes, matching project ID, component and pin counts, and actual raw paired identities. Missing/mismatched evidence leaves the original blocker intact; clean DRC or other rules do not produce this observation.
- Observed fields are not a proven cause of the native failure. No automatic synchronization, Device replacement, source modification, DRC waiver or manufacturing approval is performed. The original native DRC and all later acceptance gates remain unchanged.
- Verification: `python tests/test_import_changes_diagnostic.py` (16 synthetic cases, including three direct Python entry tests with the CLI fully mocked). Twelve historical local actual export cases independently verified that a true Device-ID mismatch is reportable, repairing only Device ID did not always clear the native Import Changes rule, and separately corrected native captures with no actual Import Changes finding produce no observation. Those private exports are not distributed. This change explains existing blockers; it does not by itself resolve them.


### Exact native empty-NET serialization compatibility

- A native copper save may add one observed default empty-name NET metadata record on a board containing real explicitly unconnected pins. The exception is limited to that exact record, without deletions, other changes, reference/pad/net/route changes, new keepouts, rail trials, or unspecified physical atoms. Every logical and physical footprint pad, PAD_NET atom and pinSwap key must be bound to the matching saved schematic; actual NC markers must cover the complete blank scope. Multi-physical-pad logical pins and standalone pads are not treated as proven by this narrow exception.
- Only fresh native saved/reopened evidence with exact pre/post DRC results, zero ratlines, official mapped netlist identity, exact archive/member hashes and independent current CAM recomputation may witness this serialization difference. The existing power, ground-return, geometry, clearance, finish and manufacturing gates remain in effect; no hierarchy or electrical network is merged or deleted by this exception. The new helper is included in the duplicate-copper-trial engine fingerprint.
- Verification: `python tests/test_empty_net_hardening.py` (18 portable synthetic cases, including changed/missing/duplicate physical pads, forged or stale CAM, typed native check counts and omitted helper). Twenty historical actual-delta replay/negative checks were also rerun locally, without simulating a native pass. A fresh normal native pipeline on a real 50-pad fixture independently confirmed one exact empty NET addition and zero native DRC/ratlines, with separate current pre/post manufacturing archives. The copper stage progressed to **needs_review**, not release: actual return projection gaps remain (for example, two bus nets about 1.106 mm and 2.283 mm, and a supply net about 13.300 mm). The fresh replay also reached finish and release diagnostic stages, with the independently remeasured same-version final CAM retaining those gaps; release remains needs_review. A second round was explicitly stopped at its local layout boundary before route/copper/native operations. Private project and CAM fixtures are not distributed; this is compatibility evidence, not manufacturing approval.


### Placement-time critical route policy binding

- The critical trial now uses the same authorized layer restrictions, per-net width and projected component-relative track keepouts as downstream routing. A POUR-only prohibition is not treated as a TRACK prohibition. Ambiguous or wrong-net endpoint atoms cannot count as a successful trial.
- Verification: `python -B tests/test_power_corridor.py` (8 portable synthetic tests covering layer restrictions, physical widths, projected keepouts, foreign route reservation, endpoint ambiguity/mismatch and invalid policies). An independent replay of 18 historical actual local layouts under identical arguments returned the same miss counts and found no previous out-of-policy saved trial paths; the change is a correctness safeguard, not a claim of improved physical routing. No manufacturing thresholds are changed and no private designs, images or artifacts are distributed.


### Scoped geometry refinement under a preserved source-grid warning

- Unchanged native schematic NETOBJECTONGRID warnings may permit another **diagnostic-only** geometry round when a complete bound native/copper/finish/release trial has a real measured, targeted route detour or non-terminal ground-projection gap. This does not waive any warning, native or manufacturing gate, other engineering blocker, or source identity check. Existing distinct-candidate/no-progress protection remains active.
- Verification: `python -B tests/test_warning_continuation.py --app app` (14 synthetic checks). A fresh actual local six-stage diagnostic run retained an unresolved native schematic-grid warning, permitted a second geometry round and detected the exact repeated bound layout/route strategy before duplicate native writes. It remained blocked for release, with no improvement or manufacturing approval claimed. Private projects and artifacts are not distributed.


### Mixed legacy symbol coordinate axes

- Read-only endpoint and symbol preview parsing distinguishes explicitly upward local schematic instances from embedded legacy down-axis (including unmarked) symbol geometry. Rotation, read-only mirror behavior, exact wire/NC ownership and ordinary all-unmarked callers remain protected; unsupported coordinate mixtures fail closed.
- Verification: `python -B tests/test_legacy_symbol_axis.py --app app` (7 synthetic cases for mixed rotation/mirror, explicit and legacy axes, wire/NC and symbol preview). Two freshly captured actual local schematic fixtures provided 177 physical pin IDs and coordinates; independently recomputing every pin found zero mismatch after this correction (20 endpoint coordinate mismatches in the second fixture before it). Existing schematic identity checks and native rules remain unchanged. This demonstrates parser correction, not electrical or manufacturing approval, and no private fixtures or images are distributed.


### Validated rotation policy reaches layout

- An explicit boolean rotate_components engineering option is now forwarded to the layout stage; invalid types are rejected before native work, absent behavior remains unchanged, and no approval/execution fields are forwarded through the layout policy.
- Verification: `python -B tests/test_rotate_pass_through.py --app app` (4 synthetic checks). Actual local same-source geometry replay on three independent boards showed the explicit flag now permits distinct legal orientation candidates. Some alternatives improve the placement proxy while others do not; this is policy correctness, not a claim of improved routing, native checks or manufacture. Private layouts are not distributed.


### Repeated functional lanes and same-layer power-bank routing alternatives

- Repeated lane inference requires full actual matched manufacturer/part/value, footprint, pin incidence and interchangeable shared passive identity. It does not guess an ownership role or copy a sample layout. The local router retains valid baseline alternatives, searches within existing authorized layers, and compares exact compiled same-layer anchor connectivity before selecting a candidate. All manufacturing and independent review gates remain unchanged; helper hashes participate in repeat-trial identity.
- Verification: `python -B tests/test_repeated_star_route.py` (18 portable test methods; unit tests mock grid/compile/metric operations and explicitly reject calls to unavailable optional third-party routing scripts, not simulated native success). In a fresh independent 78-pad two-channel low-voltage fixture, the standard workflow passed native preflight, three distinct layouts, routing, and captured fresh copper/finish/release evidence. The routing length decreased from 351.721 to 317.081 mm and vias from 16 to 10; all nine main supply-bank anchors had actual same-layer connection. The final CAM graph had no shorts, splits or orphan copper, with PCB DRC and flylines zero. All eight raw reference projection gaps were retained, each about 1.0565 mm entirely at validated PTH terminals. The board remains **blocked for release**, including actual schematic warnings, outstanding per-contact finish review and unknown load/thermal/assembly evidence. Private projects, images and manufacturing files are not distributed.


### Passive return route substitution with exact empty topology evidence

- A normalized, strictly empty not-recognized topology may now be treated like absence for the already narrow passive-only ground return substitution. Any recognized, ambiguous, cautioned or nonempty topology, explicit ground critical pair, locked/bottom geometry or other existing disqualifier remains protected. Actual same-net copper must cover every removed old stroke; failed removals are restored before fresh re-pour and verification.
- Verification: `python -B tests/test_passive_guard.py` (2 grouped synthetic tests). A fresh native copper-stage run from an exact prior routed two-rail source independently reverified 29 removed LINEs (23 ground lines, about 26.799 mm; other eligible rail lines retained exact coverage), after restoring seven failed offers. Fresh native DRC/rats zero and actual mapped CAM had one ground root, no shorts/splits/orphans. Raw terminal projection gaps and unverified thermal/current behavior remain; status **needs_review**, not whole-board or manufacturing approval. No private projects or artifacts are distributed.


### Explicit paired locked NPTH keepout and physical copper verification

- Narrow support for exact locked round non-plated holes with a bijection to both-layer locked rectangular keepout records. Both fresh copper and release CAM graphs independently verify actual NON_PLATED drill inventory/centers/diameters and reject copper outside the drilled void in the keepout. Raw flash areas remain reported; only physical drilling removes matching copper, with no margin or annulus waiver. Exact default empty-NET normalization may include these proven, unchanged mechanical atoms separately from every real logical/physical electrical pad. Unsupported or ambiguous standalone geometry remains blocked; helper code is included in repeat-trial identity.
- Verification: `python -B tests/test_mechanical_copper.py` (14 synthetic checks) plus the existing 18 strict empty-NET checks. A fresh normal six-stage native run on a local 22-electrical-pad fixture with four fixed NPTHs independently confirmed exact copper-stage metadata-only serialization, matching drill/keepout scope and a clean native ERC/DRC/reopen/ratline record. Fresh final CAM matched 22 electrical pin anchors, fourteen plated holes and four NPTHs, no shorts, splits or orphan copper, with the raw NPTH flash area still documented. Thirteen real added-copper teardrops and zero actual top legend/mask overlap were independently checked. Return projection gaps away from terminals and unresolved finish contacts still remain; status **needs_review**, not manufacturing approval. Physical mechanical tolerances, thermal and load testing are not established. No private fixture, image, netlist or CAM is distributed.


### Explicit vertical connector rotation and edge access

- Long vertical-entry connectors may rotate only according to explicit evidence bound to their actual footprint and authorized discrete orientations. Fixed orientation conflicts, missing evidence, unsupported angles, out-of-frame bodies, and incorrect requested edge placement remain rejected. The packer reserves long ports before small parts and checks physical body-edge clearance; prior default port orientation is preserved without such a policy.
- Verification: `python -B tests/test_vertical_ports.py --app app` (5 synthetic checks including evidence negatives and off-edge assessment). A real 199-pin local source with 52 × 68 mm fixed outline passed native preflight and generated nine distinct legal-body geometry candidates, compared to a prior no-legal-position failure for its long header. The selected candidate had explicitly opposed allowed orientations on its two long headers, the same longitudinal coordinate, and independently re-read body-edge clearances of 0.35 mm. Only 16 of 21 critical geometric trials succeeded and the full routing stage remained blocked; no manufacturing or assembly approval is claimed. Private fixtures are not distributed.


### Independent multiple locked sensor axes

- Legacy single-axis policy retains its exact representation and checks. An explicit multi-axis list now requires each actual locked top footprint, unique declared component, verified center/tolerance, and distinct non-overlapping exclusion circles. Every placement and saved-board readback applies all applicable body/pad/hole halo constraints; unknown/missing evidence still blocks.
- Verification: `python -B tests/test_multiple_axes.py --app app` (5 synthetic tests). A real local independent dual-sensor fixture generated valid offline placement candidates; the saved native-format candidate independently re-read both locked centers and 3 mm exclusion halos with unchanged schematic bytes. This is actual file/geometry evidence only, not a standard native run, routing, DRC/CAM or manufacturing approval. No private fixture is distributed.

### Actual circular milling contour and manufactured copper/legend verification

- A locked native circular board cutout with the documented strict geometry now requires an exact matching two-half-circle GKO milling contour, explicit physical clearance exclusions, no copper or legend inside the opening, and exact actual primary and optional via drill inventory. Unsupported GKO commands or geometry, ambiguous/mismatched contours, misplaced copper/legend, and intersecting drills remain blocked. The cutout helper is included in repeat-trial identity. This is a physical geometry proof, not machining tolerance or isolation certification.
- Verification: `python -B tests/test_milled_cutout.py` (15 synthetic checks). A fresh local normal native six-stage run with a locked 12 mm opening had independently re-read final copper/legend inside area zero on both faces, about 0.49989 mm nearest copper and 0.67554 mm nearest top legend; final CAM matched 39 electrical pads and twelve plated holes, no shorts/splits/orphans, PCB DRC and flylines zero. The stricter final GKO parser independently replayed the actual unchanged final archive and agreed with its prior native receipt. Original schematic warnings, raw return gaps and unresolved finish contacts remain; release is **blocked**, not manufacturing approval. No private fixture or manufacturing files are distributed.

### Fixed native milling contour in combined placement and routing

- A qualified locked circular opening and its rectangular board frame are preserved exactly through all stages. Placement requires a unique explicit both-layer mechanical keepout enclosing the requested clearance. Actual pad shapes intersecting that keepout, contour/frame edits, and missing or ambiguous geometry block. Routing uses the existing protected keepout solver and physical metrics rather than silently deleting the opening. Helper code participates in repeat-trial identity.
- Verification: `python -B tests/test_milled_layout.py` (6 synthetic checks). A fresh local standard native run with explicit fixed circular opening generated at least three distinct body-clear placement candidates and successfully produced a full routed candidate of 159.854 mm / 111 segments / five vias, compared with an earlier independently prepared routed baseline of 328.474 mm / 187 segments / sixteen vias. Native contour and outer frame were retained; the actual final manufacturing-layer checks verified no copper or legend inside the milled opening. Native schematic warnings, return gaps and unresolved finish contacts remain, so release is **blocked**. No private projects, coordinates, images or CAM artifacts are distributed.

### Pin-bound differential RC rows and restricted-layer retry

- Discover repeated differential input rows only from verified IC, capacitor, series resistor and vertical connector pin incidence plus explicit endpoint pairs. Preserve ambiguous or unrelated circuitry for ordinary placement. Pin-owned capacitor trials require both explicit endpoint pairs; proximity or a shared supply name alone does not establish ownership.
- When the original whole-board trials fail and a strict layer restriction is present, test a different ordering of the same exact endpoint pairs without relaxing widths, layer restrictions, clearances or board boundaries.
- Reproduce the ten portable positive and negative tests with `python -B tests/test_differential_cluster.py --app app`. In one local differential-input fixture a previously incomplete route became a complete 383.407 mm / 235-segment / 16-via candidate. Independent replay of the merged planner reproduced all 56 geometry paths exactly. The native result had clean DRC/ratlines and an independently verified 82-pad, 26-net CAM connectivity graph, but return geometry, legend clearance, contact finishing and engineering review remain unresolved. This is not electrical, physical or manufacturing approval. Private projects and manufacturing data are not distributed.

### Separate reference-ground regions

For an explicitly partitioned, rectangular two-layer board, the planner now binds every pad and net to its declared zone and preserves native locked copper/track barriers. The copper check binds every nonempty repour cache to its parent definition, then reads the actual copper and drill data. Touching zones, missing barriers, mismatched caches, unassigned pads, shorts, splits, or unanchored copper block this path. Unsupported combinations are not silently converted to a common ground.

Run the synthetic cases with `python tests/test_domain_copper.py --app app` (requires Shapely). Independent comparisons on three real routing rounds (two distinct physical candidates) reproduced their native copper-stage results and same-revision CAM net graphs. Geometric projection and one connected ground per domain do **not** prove an electrical return, insulation rating, temperature rise, or suitability for manufacture.

### Teardrops at off-centre track endpoints

A supported pad may receive a teardrop when the actual track endpoint lies strictly inside its native pad shape and the measured copper on that net and layer connects the endpoint to the pad centre. Centre-aligned contacts keep their previous priority. An edge-only contact, split copper, insufficient neck or clearance, and unsupported drill geometry do not qualify.

Run `python -B tests/test_offset_endpoint.py --app app` (six synthetic tests). On one two-layer fixture, the previous planner reproduced eight measured shapes. On the same input this change retained all eight and accounted for seven additional native shapes in the exported artwork, adding 0.306067 mm² of copper in the exported files. Native shape bodies and the independently exported artwork were compared; this does not establish board acceptance, solder performance or current capacity.

### Alternate teardrop profiles without replacing verified contacts

When the first profile cannot form a teardrop, the planner can try a narrower shoulder while preserving the minimum attachment width and clearance. It only fills unresolved contacts. It does not replace a successful shape, reclassify an unsupported contact as passed, or count overlapping gains twice.

Run `python -B tests/test_adaptive_taper.py --app app` for 15 portable tests. On the same two-layer input as the off-centre endpoint check, all 15 prior shapes remained, and nine further shapes added 0.202730 mm² to the exported copper. Both native shapes and their presence in two separate exports were verified. Remaining contact and return-path findings keep the candidate under review.

### Preserve power-pour outlines at native coordinate precision

A valid proposed power-pour outline can acquire a tiny backtracking edge when the editor rounds its coordinates. Before writing **new** power regions, the generator rejects unrecognised topology loss. For one isolated one-grid-step backtrack, it may remove the two redundant vertices only after checking the resulting polygon, displacement, changed area, allowed copper, routed centre lines and pad anchors. Existing board or manufacturing files are never repaired by this helper.

Run `python -B tests/test_native_region_quantization.py --app app` (nine synthetic tests). In one local routing fixture the affected native outline changed from 154 self-intersecting vertices to 152 valid vertices. Four other outlines were unchanged; all five were checked in the reopened file. The exported copper graph had no shorts or split nets. Native netlist exports still differed, so the independent identity check **blocked the copper stage**. This is a geometry fix, not fabrication approval.

### Keep copper constraints visible during layout

The layout planner now receives the declared ground-plane layers, edge margin and layer-specific exclusions. On supported two-layer boards it can suggest locations for possible ground stitching, but only when both faces, physical pads and drills are accounted for. These points are **not** routed vias or verified return paths. A missing or one-sided plane yields no suggestion. Changing either this geometry logic or the native copper-precision helper invalidates the copper reuse fingerprint.

Run `python -B tests/test_layout_copper_constraints.py --app app` (nine tests). Replaying the same component positions on a dual-channel fixture produced eight opportunities, seven when a bottom-layer exclusion covered one point, and none without the plane. The layout score did not change. A second fixture retained its explicit 0.35 mm margin rather than silently using 0.50 mm. No copper or vias were added by either comparison.

### Diagnose and trial wider existing ground-via lands

The [ground via diagnostic API](app/GROUND-VIA-TRIAL.md) can return a **candidate copy in memory** with larger lands on existing common-ground through-vias. It requires independent source, copper and drill identity, allowed land sizes and explicit positive margins. It never enlarges the hole, invents a ground connection, approves a design or runs automatically from the desktop.

Run `python -B tests/test_via_neck_guards.py --app app`, `python -B tests/test_via_neck_trial.py --app app` and `python -B tests/test_ground_corridor.py --app app` (33 synthetic tests). On one two-layer fixture, the API reproduced the exact revised native input and declined a second change after rechecking the result. In independently captured artwork, the five selected ground-terminal pairs went from zero to five planar-width witnesses at 0.3048 mm. This does not establish a return current, impedance, ampacity or manufacturing approval.

### Preserve each physical land of a shared logical pin

Routing and exported-artwork checks now distinguish separate native top-side rectangular SMD lands with the same logical pin number. Each land must bind to its saved device, footprint, pad UUID and pad net; its own exported probe must agree on position, angle, dimensions and net. The artwork must cover the transformed land within the existing coordinate tolerance. This does not rename a net or alter the source board. Other ambiguous repeated-pad geometries remain unsupported.

Run `python -B tests/test_repeated_route_atoms.py --app app` (14 synthetic tests). In a local fixture with nine lands sharing one logical pin, 85 lands now yield 85 distinct routing endpoints rather than 77. Across four previously captured artwork packages, an unrelated exported net-name mismatch still blocks validation. This is a pad-identity fix, not manufacturing approval.

### Recover a verified post-routing power bank

For a single explicitly requested power rail, a failed early layout estimate need not prevent a later bank. After routing, the generator can test a compact power-pour outline using the actual same-layer traces, mapped pads and required anchors. It rejects foreign-copper or pad-clearance intrusion, excluded regions, lost anchors and inadequate neck geometry. The original constraints are rechecked after coordinate rounding and again on the saved outline. If the original mask cannot be recovered, the tentative bank is discarded; the ordinary routed corridor remains available.

Run `python -B tests/test_power_witness_bank.py --app app` and `python -B tests/test_standard_bank_guard_failure.py --app app` (17 synthetic tests). In one local fixture a six-anchor saved outline measured 98.984 mm². The independently reopened manufacturing artwork contained 91.709 mm² on the rail's top-layer connected component, 69.030 mm² more than before repouring, with no added copper outside the permitted area. A geometry witness does not establish ampacity, thermal rise or the actual return current. This board still needed engineering review.

### Explain raw flying-probe net-name disagreements without approving them

The copper stage can now add a read-only explanation when the official design net and a flying-probe export have different names. It keeps both original names and the normal blocking result. The explanation needs the same design identity, unambiguous before/after archives, all physical endpoints and their connected copper roots, plus full-width contact and trace footprints. Missing or contradictory evidence is reported instead of guessing an alias.

Run `python -B tests/test_cam_probe_identity.py --app app` (17 synthetic tests). In four archived manufacturing outputs from two iterations, all four normal checks still refused a naming disagreement. The separate diagnostic located both endpoints and four trace segments on their measured copper component. It neither edits the design nor grants manufacturing approval.

### Include native footprint documentation strokes in device-spacing estimates

The placement estimate now includes the half-stroke width of supported local layer-13 footprint vectors using the component's actual rotation and side. The observed normal stroked circle is identified separately from other conservative vector estimates. Unrecognized or unmeasured local shapes block this estimate; board-layer objects are not treated as footprint extents. Nothing here creates copper or silk, or certifies device spacing without native checks.

Run `python -B tests/test_native_device_spans.py --app app` (13 synthetic tests). In a two-candidate comparison on the same schematic, the old model predicted 0.50 mm at two pairs where the original editor measured zero. Accounting for the actual stroke reproduced the collision markers. The revised placement had approximately 0.58 mm for both pairs in the model, and rereading the saved candidate showed no native PCB violations. A schematic component-property warning remained; this is not manufacturing approval.

### Run ground-via land rework through the normal copper stage, if explicitly requested

The [opt-in policy](app/GROUND-VIA-STAGE.md) adds a narrowly scoped trial to the standard copper stage. With no permission bound to the source and named ground-terminal pairs, behavior is unchanged. The stage compares a preserved candidate with a separately rebuilt and reopened copy, matching both sides' via flashes, drills and copper and checking every saved native record, including embedded libraries. A failure retains the prior candidate; even a genuine improvement is not release approval.

Run `python -B tests/test_via_neck_stage.py --app app`, `python -B tests/test_via_neck_final_flash.py --app app` and `python -B tests/test_via_neck_full_container.py --app app` (43 integration and conservation tests). In a real standard-stage trial, widening five existing copper lands without changing their holes took measured geometric coverage from zero of five ground-terminal pairs to five of five at both 0.3048 and 0.320 mm. Existing layout and design records were preserved apart from the selected land diameters, the two corresponding ground fill caches and native save-session metadata. Actual return current and manufacturing fitness are still unverified.

### Keep an explicitly mounted module clear during placement

A board can declare a rectangular physical body mounted on exactly two locked top-side supports. The planner binds the declaration to the source PCB, footprints, positions, orientations and board outline. It reserves that volume's projected area during placement and independently checks the actual saved footprint geometry during later stages. Unknown body geometry, unlocked supports, out-of-frame envelopes and unmodelled mixed-side assemblies are rejected. This is a planar mechanical constraint, not a copper keepout or a 3-D fit certificate.

Run `python -B tests/test_external_module_envelope.py --app app` (15 synthetic tests). In a local two-round run, all six saved routing/copper/finish candidates preserved the declared envelope, while applying it to the earlier unlocked seed was refused. Both independent manufacturing-archive readbacks still had 105 physical probes and one ground root. Other return-path and independent review requirements remained open.

### Repair one obstructed supply branch during local route selection

If the local planner's own provisional winner cannot form its single requested supply bank because a bend is too close to another net, it can try a bounded set of alternate bends on one branch. Each alternative is recompiled against the board's actual pad and route clearances and its required critical connections. It keeps the original plan if none improves the bank under those checks. User-specified or locked paths, unsupported ground domains, milled cutouts and unmodelled assembly constraints are left alone. This does not infer a copper keepout from a component body or authorize editing a saved design.

Run `python -B tests/test_rail_escape_refinement.py --app app` (12 synthetic tests). In an independently replayed local example, six full route trials changed one of 17 branches without supplying the target path. The resulting 76 track and two via payloads exactly matched a previously measured native candidate, not a new manufacturing or current-capacity approval.

### Keep measured SES minimum widths on their authenticated export grid

For a routed SES with one unambiguous mil/1000 resolution, normalize its required minimum width outward to that measured grid, never below either the imported width or the design minimum. This avoids false width transitions that can prevent otherwise legal corner trimming. Files with unverified scale keep the original width-floor behavior; conflicting physical resolutions are rejected. This is not a change to spacing or manufacturing thresholds.

Run `python -B tests/test_ses_width_grid.py --app app` (16 synthetic tests). Independent replay of the same saved SES and DSN retained all 392 tracks and 20 vias of a previously measured layout and eliminated the residual false corner classifications. A later real three-region native candidate preserved those exact route payloads and passed its connectivity checks, but its measured copper-neck lower bound remained below the requested threshold. The manufacturing gate still refused it.

### Re-fit a prospective single-rail bank after an actual copper collision

An independently checked prospective bank may become invalid after routing. If the original bank actually intersects foreign routed copper and its required clearance, the writer may seek a new compact connected geometry for that one explicitly requested non-sensitive supply rail. It replays the original collision, requires the same physical anchors and main branch, and stays within the independently reconstructed original board, exclusion, pad and route mask. If that mask cannot be bound, the tentative shape is discarded and the earlier safe routed-corridor behavior applies. Other rejection reasons are not reclassified as collisions.

Run `python -B tests/test_post_route_collision.py --app app` (10 synthetic tests). Independent real-input replay confirmed a feasible seven-anchor region and the fail-closed corridor fallback under an injected missing-domain error. A real reopened board showed no foreign copper intrusion, but the initial copper-neck requirement still failed. A separate local width edit and new native measurement were required; this module does not perform that edit. Return-path and thermal requirements remain independent blockers.

## Explicit single-driver fanout placement hypotheses

The layout-feedback entry now considers an additional pin-derived candidate family only when explicit same-net endpoint pairs bind uniquely to real physical pads across modeled orientations and compatible single-driver topology. Missing/ambiguous pairs, unsupported domains or mechanical and locked-route scopes retain the ordinary search. Candidates still go through the unchanged geometry, local trial-routing, ranking and acceptance gates. The helper is included in the repeat-engine fingerprint; changed or missing code cannot authorize reusing old evidence.

Run `python -B tests/test_single_driver_fanout.py --app app` (22 synthetic tests). The frozen candidate passed all 75 regression invocations across the portable cloud and local Windows suites (60 + 15; 634 counted test cases; overlapping software checks, not independent boards). In an independent same-source offline standard layout replay, 13 explicitly verified physical endpoint pairs consistently yielded eight new position hypotheses; their exact position maps matched the corresponding historical candidate lineage. The currently selected route trial shortened one critical link from 17.314 to 6.680 mm and eliminated one previously unresolved preliminary power-bank constraint. Whole-board trial length increased from 244.536 to 254.672 mm and vias from 12 to 14, a tradeoff under the existing multi-objective selection. Another shorter trial was not selected. The layout-diversity requirement remained unresolved, therefore the result remained **needs_review**. The currently selected layout differs from the historical native-inspected candidate; no archived manufacturing or native acceptance is reused or claimed for it. This correction adds scoped search capability, not a guaranteed global optimum or electrical/thermal/manufacturing approval. Private designs, coordinates, identities, raw reports, archives and images are not distributed.


### 可选的实际 CAM 丝印诊断（严格只读）

工程策略显式设置 `"actual_cam_silk_only": true` 时，精修阶段从已绑定的原生铜阶段读取实际制造包的不可变字节快照。按真实 RS274X 文字区笔画和其余图元分别重建实际墨形，核对整层合成、阻焊相交面积与板框；原始顺序、整数坐标及笔画数量独立保留。**该导出格式的聚合文字区不含逐原生位号/文字内容标识。位置、字号、笔画区间数量不能证明文字归属、字形内容或完整笔画。** 因此输出 `hold_unverified_glyph_authority`、空移动列表，不推断哪个位号应移，也不声明非文字区等同于全部固定包丝印。

默认行为不变。显式选项为 `needs_review` 的只读诊断，不自动调用原生写入、位号平移、Gerber 修改或回退旧近似写入器；独立后验通过接口亦保持关闭。仅支持所核实的双层矩形板与严格实际导出语法。未知层、笔画、语义标志、重复轨迹、不一致制造快照或缺失权威一律待审。精确原生十进制记录/制造命令防护工具本身不证明位号归属或允许修改。

未来前置条件：在受控且独立验证的 Windows 原生隔离事务中，从同一冻结工程以官方支持的对象身份仅隐藏一个明确可见的位号，保存、重新打开，取得两份同版真实制造包与原生完整字段对照。需证明唯一变更是该原生文字的可见性，逐笔差分及实际遮叠关系完整可辨；其它文字、固定丝印、所有铜/孔、板框/电气/封装/其他设计文件必须守恒。任何隐藏仍被相同墨形覆盖、无法证明全部笔画、其它导出变化、来源/文字身份/官方API不确定都须保留 HOLD。该事务及文字权威目前未实现、未在 Windows/实际板验证，不读取用户提供的自称权威 JSON 作为替代，也不能使用系统近似字体或模型猜字。后续独立验证后才可研究真正逐位号安全平移。固定包丝印、回流、热和整板其他验收仍分别保留。

### 当前 Dot 完整 PCB Skill（独立候选）

在「布局布线联合优化」选择 AI / 明确路径直布，并单独勾选「当前 Dot + AI 全流程（无需 API Key）」。不得同时授权 API 或保留已有布局、提供预设路径。确认后复制当前唯一工作流指令发给当前 Dot。本程序不替用户发送任务。

命令行同一入口：`python app/skill_pipeline.py run <native-project.eprj3> <existing-empty-independent-output> --policy <engineering-policy.json> --dot-full-minutes=-1`（工程约束须明确指定 `"route_engine":"specified"`；保持 stdin 控制管道打开，关闭即取消；也可明确授权 30、60、120 分钟）。

三套完整器件位姿由 Dot 规划，原生几何引擎保存并按真实约束选优。独立复核请求绑定选中实际 PCB、全物理焊盘和路径规则，返回所有网络的具体线段拐点和换层，而非算法模式；无授权、回执错误或路径不通都不会静默切到传统路由。真实局部试布后逐阶段铺铜、精修及制造层检查，另一个独立审查请求包含当前同版实际 PCB、阶段证据和已生成的 CAM 图面。返工从未修改的同一来源开始，按可执行真实反馈重规划，重复几何、无进展、工程或证据阻塞、取消或到期停止。Dot 回执只表示建议/审查，不是制造批准；旧默认本地与 API/只读预览流程保持不变。


### 隔离历史验证（源码运行环境）

显式传入已结束的本地 Dot 工作流和独立核对的清单 SHA256 时，先由单个 Python 子进程执行原有完整历史验证，成功退出收回子进程内存后，才允许建立新的规划流程。原有历史验收条件不变；超时、子进程错误、输入改变、输出超限或绑定失败均停止，不回退到缓存或主进程验证，不批准任何设计或制造结果。

源码入口：

    python app/skill_pipeline.py run <project.eprj3> <empty-independent-output> --policy <policy.json> --dot-full-minutes=60 --prior-agent-candidate <terminal-workflow.json> --prior-agent-manifest-sha256 <sha256>

仍需满足原有项目和显式授权约束。当前源码入口依赖实际 Python 解释器及完整 app/ 模块；桌面源码通过 local Python CLI 运行。旧版构建脚本和未验证的冻结可执行文件不属于此项支持承诺，冻结运行显式拒绝；未制作新版安装包。 公开源码的现有完整路由适配测试仍需 dsn_rewrite、ses_import、route_accept 等路由模块；本项隔离验证不补齐该依赖或证明完整布线。

离线软件回归：python -B tests/test_bounded_warm_worker.py，使用公开匿名合成的工程和实际子进程，不调用原生 EDA。
