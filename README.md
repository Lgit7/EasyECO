# EasyECO · AI 辅助工程改版

#嘉立创EDA AI生态热身赛

为维护已有嘉立创 EDA 工程的工程师提供可审查的变更计划、局部修改及回归证据。当前处于立项准备阶段。首个目标是接口器件换型，先验证引脚重排和锁定区域保护。

## 本地复现

Python 3.11+，仅使用标准库。Windows PowerShell 在本目录运行

```powershell
python -m venv --without-pip .venv
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe doctor.py
```

最后一项需要已打开的嘉立创 EDA 专业版及 PATH 上的 lceda-pro。它只读取桥接和模式，未连接、版本不符或结果通道不可用时返回非零。可先运行 lceda-pro open --headless，结束后只关闭自己创建的会话。

四个合成数据测试分别预期允许授权重排、拒绝锁定对象移动、拒绝关键引脚错接、拒绝目标缺失。它们验证比较逻辑，尚未覆盖真实 EDA 修改。见 [目标验收表](ACCEPTANCE.md) 和 [立项草稿](PROPOSAL.md)。

保留真实开发历史。仅使用有权公开的测试工程。凭据、客户工程、未经脱敏的运行日志放在仓库外。官方 [CLI Skill](https://github.com/easyeda/easyeda-cli-skill) 单独安装，开发基线为 0bbcd31e0903db6b4ca2db35129d8a68fea27bb0。

