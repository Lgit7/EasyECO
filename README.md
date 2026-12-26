# EasyECO · AI 辅助工程改版

#嘉立创EDA AI生态热身赛

EasyECO 帮助硬件工程师核对连接器换型后的引脚映射。当前提供**跨文档检查、受限换脚与失败回滚**，输入原板、工程师确认的换脚表和候选新版，输出 JSON 变更计划或差异报告。使用 Python 3.11+ 标准库。默认发布还需嘉立创 EDA 专业版 CLI。

## 实测与修复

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
- 不解析封装库来证明焊盘完整性，不验证实际铜连接。check 只读。apply 的修改范围见下文。尚无 BOM 更新、模型接入或 ERC/DRC。通过仅代表已覆盖字段符合计划。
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

限制包括单板、平坦命名空间、同名标签视为同一网络、按页读取嵌入符号。镜像、非直角、无标签、只接到线段中部或无可比 PCB 网络的引脚可能返回 unresolved。多单元重复位号会拒绝解析。工具未计算分层网络、电气连通性或间接影响。请结合 EDA 原生网表复核。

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
