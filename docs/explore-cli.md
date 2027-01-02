# 独立只读探索 CLI

`pocketdive_explore.py` 接受一句中文或英文请求，利用现有 BYOM `LocalPlanner` 解析单个英文界面目标，再用 `Explorer` 逐屏查找。无需指定评测题号、英文目标或测试分支；不读取固定任务，也不采用评测的“两次界面变化”成功门槛。已经看见目标时不发送输入。

这是受审模拟器上的只读导航入口。它保留 PR #9 的原生控件、截图/OCR、菜单词表、开关/滑块排除、前台身份、截图时效、动作前重新校验和独立终点回读。它直接复用 `evals.explore.run` 中的观察与动作守卫以及已有设备适配器，不调用 `main`、`tasks`、`trial` 或 `run_app`。冻结评测文件保持原样。

## 准备与运行

只在可丢弃的云端模拟器使用，并传入 `--authorize-sandbox`。安装 `requirements-icon.txt`，准备 Tesseract 的英文 OCR、ADB 或本机 Appium/XCUITest。`--help` 和离线回归测试不需要设备或模型服务。

| 应用参数 | 受审环境 | 启动前要求 |
| --- | --- | --- |
| `android` | API 28 Android 模拟器，480×800，英文系统设置与现有受审 MenuWitness | 用普通入口打开系统设置；默认 `emulator-5554`，可用 `--serial` 选择其他模拟器 |
| `clock` | 同版 Android 模拟器，现有受审 Fossify Clock APK 与 MenuWitness | 固定 `emulator-5554`；沿用既有启动、APK 摘要和弹窗 UID 校验 |
| `ios` | iOS 18.5 模拟器，750×1334，英文系统设置 | 普通入口打开设置；提供现有 `--ios-session`，Appium 默认回环 `http://127.0.0.1:4723` |

此 CLI 不创建或清空设备，不安装应用，不启动模型服务。iOS 会核对 Appium session 的 UDID 与本机已启动模拟器；Android 拒绝物理设备和未受审版本。建议从应用首页开始；当前不跨未知上级页面返回。

本地文本模型：

```bash
python3 -B pocketdive_explore.py '帮我找到字体大小页面' \
  --app android --authorize-sandbox \
  --planner-model your-model \
  --planner-url http://127.0.0.1:8080/v1 \
  --output ./explore-evidence
```

中英文请求都可使用问句，例如 `字体大小在哪儿？` 或 `Where is the font size page?`。这指请求语言，设备界面仍须是受审英文界面。模型必须解析出单个目标；歧义、多目标、写操作或无效结构会停止。不提供自动写入或搜索框输入。

用户自备 HTTPS Chat Completions 服务：

```bash
python3 -B pocketdive_explore.py 'Where is the font size page?' \
  --app android --authorize-sandbox \
  --provider openai-compatible \
  --planner-model your-model \
  --planner-url https://your-provider.example/v1 \
  --api-key-env POCKETDIVE_MODEL_API_KEY \
  --output ./remote-explore-evidence
```

密钥预先放入指定私有环境变量，禁止放在命令参数中。复用既有 BYOM 的 HTTPS 校验、拒绝跳转、密钥从子进程环境移除、响应大小和累计预算限制。也支持现有 `--provider deepseek` 的受限模型配置与 `--json-mode prompt-only`。目标解析与菜单建议共用一个 planner，不为每次建议重置预算。

只发送请求及文本菜单信息，不发送图片；没有远程视觉选项。`--max-model-calls` 包含目标解析，最多 7 次；其中菜单建议最多 6 次。最多 16 次决策、340 秒，参数只能下调。CLI 为文本调用传入固定任务期限：单次传输最多 120 秒，并按剩余时间截断；原有调用者的默认 45 秒行为不变。剩余时间不足 46 秒时不再启动推理，返回后仍重新检查总期限，不重试推理或输入。底层有界观察 RPC 可能在总期限后返回，但过期结果不能再触发动作或成功状态。

## 结果与停止语义

标准输出是单行 JSON：`success`、解析后的 `target`、`match`、错误类别和 `evidence` 目录。退出码 0 表示通过独立终点回读，1 表示停止/未完成，2 表示参数无效。`match=title` 要求页面标题，`row` 只要求可见设置文本；字号、显示大小等预览页强制标题验证。

证据目录包含 `result.json`、逐屏原生树、截图、动作前检查帧及最终独立回读。输出目录必须是新目录；默认创建唯一临时目录。不会覆盖已有证据。证据包含界面内容与用户请求，请自行按私有数据保管。传输异常只记录错误类型，避免把服务端错误中的密钥写入日志。

语义目标由模型解析，结果会明确显示该目标；这不证明模型对所有自然语言都理解正确。菜单建议不能扩大可点击词表或注入坐标；新目标文本可以作为终点证据，但不会自动获得点击权限。支持范围以既有受审菜单和终点可见文字为准，不支持任意应用和任意设置路径。

发现陈旧观察时最多完整重读 3 次，并重新决策及校验；输入一旦发送且结果不确定，立即结束，不重发、不重启会话。最终回读文字、布局签名或目标位置不一致也不能成功。

## 回归验证

```bash
python3 -B -m unittest discover -s tests -p test_explore_cli.py -v
python3 -B -m unittest discover -s tests -v
```

新增测试不读取冻结题集。覆盖双语自由请求、拒绝写入和畸形模型输出、BYOM 文本请求及全局预算、密钥处理、设备边界、陈旧观察、不确定回执、原生/像素动作守卫和独立回读。合成设备测试替换 OCR 识别边界，不代表真实模型和模拟器上的成功率。

## 独立云端 CI

测试分支 `codex/readonly-explore-cli` 的 `explore-cli.yml` 分别在 Android 和 iOS 上运行中英文 × 本地/HTTPS BYOM 四个场景。真实模型为既有校验摘要的 Qwen3-4B，设备为上述受审模拟器。独立场景在 `tools/explore_cli_acceptance.py`，不修改冻结评测集。

HTTPS BYOM 使用临时证书和凭据的回环服务，转发到真实本地模型，验证自定义端点、不同模型别名、认证及纯文本请求；不声称已验证第三方供应商的可用性。临时 TLS 私钥和凭据不写入 CI 工件。每项须至少两次经守卫的界面变化、模型导航建议和独立标题回读。任何场景失败都使任务失败；不自动重试不确定输入。工件保留 7 天。

设备任务启动前，独立的真实模型合同检查会先覆盖 Android/iPhone 的中英文页面请求（含本轮设备场景及其他导航标题）。解析器从设备类型与已有受审导航词表获取上下文；词表无顺序、无路径，也不是可见页面的证据。预期答案只由测试宿主核对，不传入模型，不增加任何点击权限。

目标解析使用结构化 JSON Schema 限制字段与 `match` 枚举，同时继续独立检查输出形状、标签格式和拒绝状态。`--json-mode prompt-only` 可供不支持结构化输出的服务使用，但不关闭本地校验；重复字段或不合法枚举不会触发输入。
