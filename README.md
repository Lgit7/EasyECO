# EasyECO · AI 辅助工程改版

#嘉立创EDA AI生态热身赛

EasyECO 帮助硬件工程师核对连接器换型后的引脚映射。当前提供**只读原理图与 PCB 检查工具**，输入原板、工程师确认的换脚表和候选新版，输出 JSON 变更计划或差异报告。只使用 Python 3.11+ 标准库，无需登录 EDA 或配置模型密钥。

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
- 不解析封装库来证明焊盘完整性，不验证实际铜连接。当前没有自动改板、原理图同步、BOM 更新、模型接入或 ERC/DRC。通过仅代表已覆盖字段符合计划。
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

示例映射只适用于要互换 1、2 脚的双脚器件。verify 联合核对原版与新版的跨文档一致性、PCB 回归结果、目标原理图脚号、其他位号的已提取信息。当前联合模式要求目标封装保持不变，并保留单单元推断标记供人工复核。修改封装须另行审查。通过不表示物理布线或器件选型已验证。计划中的摘要只覆盖所提取的 PCB 字段，原理图比较不含图形位置和导线形状。
