# 独立推理与回放记录

2026-12-26，工具版本 29b913d。两个独立 CLI 进程各执行一次新推理，每次输入同一份说明和五条合成需求。未向模型提供参考答案、私人工程或回放脚本。每次调用一次生成五组 JSON，随后用 EasyECO 对公开测试夹具实际执行。不是五次独立采样，也没有测试模型自主操作编辑器。

|客户端|请求选择|记录标识|通过|
|---|---|---|---|
|Codex CLI 0.174.0|gpt-6-luna|显式选择 gpt-6-luna，事件流未另列服务端版本|5/5|
|Claude Code 2.1.337|sonnet|本机路由返回的 modelUsage 为 deepseek-v4-flash|5/5|

Claude Code 输出了 unrecognized_model 提示。按用量记录标注模型，不计为 Anthropic 模型，无法仅凭客户端记录独立证明上游厂商。未按厂商数量申报加分。此前尝试的 gpt-5.4-mini 被账号拒绝，未计入。凭据、会话 ID、环境配置和客户端内部日志不公开。

## 离线复核

在含本目录的仓库根目录运行以下命令。决策文件是两次独立推理的正文，结果文件是程序实际输出。换行符可能影响文件摘要。

```sh
python replay.py evidence/agent-29b913d/gpt-6-luna.json
python replay.py evidence/agent-29b913d/deepseek-v4-flash.json
```

正确交换应得到脚 1 接 TX、脚 2 接 GND。保护 GND、原始接法错误、脚 3 不存在三例应拒绝。只读查询应返回 U1.esch2 的 U1.2。结果 JSON 中的 no inference 表示回放阶段不再调用模型。

## 重新进行推理

需要已登录客户端和相同模型权限。PowerShell 7 在仓库根目录读取公开输入，然后在独立空目录运行，结果保存到本地。第二个命令的实际模型受本机路由配置影响。另行检查 modelUsage 后再记录。独立推理会消耗模型额度。

```powershell
$prompt=(Get-Content examples/agent/prompt.txt -Raw)+(Get-Content examples/agent/tasks.json -Raw)
$work=New-Item -Type Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
Push-Location $work.FullName
$prompt | codex exec --ephemeral --ignore-user-config --skip-git-repo-check --sandbox read-only -m gpt-6-luna --json -o luna.json - > events.jsonl
$prompt | claude -p --tools "" --strict-mcp-config --no-session-persistence --output-format json --model sonnet > response.json
(Get-Content response.json -Raw | ConvertFrom-Json).result | Set-Content routed.json
Pop-Location
python replay.py "$work/luna.json"
python replay.py "$work/routed.json"
```
