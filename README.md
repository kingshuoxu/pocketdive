# PocketDive

一个面向自有 Android App 的视觉操作原型，受 Skydive 的实时交互启发，与 OpenAI Skydive 无关联。当前是电脑端 CLI，不是独立手机 App。Android 支持 ADB，iOS 为授权 Appium 测试设备预览。

**连续画面 → 最新一帧 → 本机 OCR 优先 → 可选轻量图标定位 → VLM 兜底 → 审核后操作**

- ADB 连续输出 H.264，FFmpeg 解码；只留最新帧，不让旧帧排队，不写入录屏文件。
- 单步点击有明确目标时，Tesseract 高置信、唯一匹配即可定位；不调用模型。还可选用同一目标的 PNG 模板定位无字图标。视觉模型兜底时同时收到图片和 OCR，可按唯一匹配的 OCR 文字定位按钮，也可建议坐标点击、滑动或停止。
- 默认只观察。实际点击须显式加 `--apply` 并逐步确认；只接受指定测试包在前台、竖屏尺寸匹配且复核帧未变化的操作。Ctrl-C 停止。
- 首版不支持语音、键盘输入、后台操作、手机端独立运行或跨 App 自动化。外部模型 API 为用户自选的显式选项，费用由用户的模型账户承担。iOS 只提供测试设备接口（见下文）。

## 本地运行

依赖 Python 3.10+、FFmpeg、Tesseract。连真机时另需 Android Platform Tools。中文 OCR 安装 Tesseract 简体中文语言包并用 `--lang chi_sim+eng`。建议使用无私人数据的授权测试机，保持竖屏、先打开自有测试 App。

```sh
adb devices -l
python3 pocket_dive.py --serial YOUR_SERIAL --package com.example.yourtestapp --steps 3
```

无需启动模型，就可以根据唯一的文字命中生成单次点按建议：

```sh
python3 pocket_dive.py --serial YOUR_SERIAL --package com.example.yourtestapp \
  --task '点击「下一步」' --lang chi_sim+eng
```

也可用 `--target-text '下一步'`。已知的无字图标可以加 `--target-text '设置' --icon-template gear.png`，并先安装可选依赖 `python -m pip install opencv-python-headless`。模板只能识别相似的已知图标，不会推断任意图标的含义。有重复、低置信或未匹配时，没有配置模型就停止。这个快速路径是单步定位，不是多步任务规划器。

可选的 [OmniParser 试验与接法](docs/omniparser-trial.md)：不命中时交给本地图标检测和描述，之后才用通用 VLM。`--target-region` 可限定明确指定的象限。

指定一个支持图片输入、兼容 Chat Completions 的本机模型服务得到动作建议：
支持 JSON Schema 的模型服务可以加 `--structured-json`，不符合格式的输出不会触发手势。

```sh
python3 pocket_dive.py --serial YOUR_SERIAL --package com.example.yourtestapp \
  --endpoint http://127.0.0.1:1234/v1 --model YOUR_LOCAL_VLM \
  --task '找到并打开设置页' --lang chi_sim+eng
```

加 `--apply` 才允许发手势。确认时请看设备屏幕，只操作自己的测试 App。OCR 定位后，用确认前后的两张无损截图严格复核，并核对它们与视频画面一致；其他定位方式仍要求复核帧逐像素一致。动画、光标闪烁或帧流停滞都可能让操作停止；不要关闭检查来处理。停止后可在新画面重新试。当前不证明画面中没有系统悬浮层，操作也可能导致 App 自身跳往别处；离开测试包后循环会停止。不运行登录、付费或数据删除任务，不采集音频，不接触锁屏。录屏能力受系统权限、设备厂商及受保护窗口限制。
单次点击可用 `--target-text ENABLE --apply --expect-text DONE` 加上结果验证。目标必须在新画面中消失，预期文字必须出现且唯一；如果没看到，报告“未验证”，不会重试点击。

若系统的 H.264 录屏不出帧，可显式加 `--capture screencap` 逐次取 PNG。这不是视频流，速度和连续性不同。

默认截图只发给用户指定的回环地址，不跟随重定向。本机模型服务如何处理请求取决于它自身；请使用自己控制的服务。不要在任务或测试画面放入真实私人信息。

### 口语目标与保存验证（实验）

在专用模拟器测试应用里，支持部分中英文口语句式、筛选入口和同屏分组选择。中文短标签识别需要简体中文语言包和 `requirements-icon.txt` 中的 OpenCV。使用 `--goal-profile vehicle-filters` 可启用选车词表，例如“帮我找一下纯电车，按价格排序，停在结果页”。

默认完成条件只核对屏幕。需要验证保存时，使用 `--verify-persistence` 对接独立测试程序。只有 `completed` 和 `persistence_verified` 同时为真时，才能报告数据已保留。详见[独立回读协议和端到端测试](docs/verified-goals.md)。

在隔离测试应用中，增加 `--model-actions` 可让本机文本模型逐步选择可见控件。每次点击前都要用独立截图复核，模型选错时不会自动改点其他按钮。用 `model_trace` 复查每个已验证的动作。运行方式和边界见[逐步模型规划与端到端测试](docs/model-actions.md)。

[移动端稳定性验证](docs/mobile-stability.md)在 Android 和 iOS 模拟器上分别连续运行 20 次跨应用设置和多字段输入，逐次核对重开后的值与原生操作计数。

[多步只读探索](docs/read-only-exploration.md)支持在云端模拟器中逐屏查找、滚动、走错后返回和终点回读。当前覆盖 Android 设置、Fossify Clock 和 iOS 设置。

[独立只读探索 CLI](docs/explore-cli.md)接受一句中英文查找请求，复用 BYOM 配置与实时动作守卫，不依赖固定评测题目或测试分支。

### 自带大模型（BYOM）

用户可以自选 OpenAI-compatible Chat Completions 服务，包括本机 Ollama/LM Studio 或自己的 HTTPS API 服务。模型名和 Base URL 由用户配置，PocketDive 不内置任何 API Key，不需要在 GitHub 增加 Secret。

- **自主长任务（实验）**：本机 OCR 观察、用户自选的文本模型拆解目标，然后逐步校验。默认不把截图发给外部文本模型。
- **远程视觉兜底（可选）**：需要显式设置视觉模型和 `--allow-remote-vision`，仅在 OCR 无法完成定位、模型请求视觉帮助时才发送图片。可能产生 API 费用并把测试图像交给该服务；建议使用合成测试数据。
- **本机模型**：保持回环地址，无需 API Key。

在 Bash 中私下读取 Key 到环境变量（输入不回显；不要把 Key 放在 CLI 参数、配置文件或脚本）：

```sh
read -r -s -p 'API Key: ' POCKETDIVE_MODEL_API_KEY; echo
export POCKETDIVE_MODEL_API_KEY
python3 autonomous.py --serial emulator-5554 --package com.example.pocketdive \
  --provider openai-compatible --planner-url https://YOUR_PROVIDER/v1 \
  --planner-model YOUR_TEXT_MODEL --goal 'Set Theme to Solar; finish on SUMMARY'
unset POCKETDIVE_MODEL_API_KEY
```

上述默认只给出首个提案；要在项目自带的专用模拟器测试 App 中执行实验任务，请按 [自主任务说明](docs/autonomous-agent.md) 显式授权。远程单步 VLM 用法见同一文档；iOS 实际输入仍受当前测试接口边界限制。不同 API 的兼容性和支持的模型能力由供应商决定。

## 验证

```sh
python3 pocket_dive.py --video your-synthetic-fixture.mp4 --steps 3
python3 -m pip install opencv-python-headless  # 运行完整测试套件时需要
python3 -m unittest discover -s tests -v
```

开发验证：
- 已跑：22 项自动化测试，包括 OCR 命中时 HTTP 请求不增加、图标模板重名拒绝和两者失败后走模型。合成片段经过 FFmpeg、真实 OCR 和本地 HTTP 模型替身；另用模拟 ADB 的实时 H.264 管道验证多帧采集和单次点击后的 OCR 校验。校验请求图片、OCR 和动作格式；测试坐标映射、前台限制和回环地址检查。
- 安卓模拟器结果见 [实测记录](docs/android-e2e.md)。
- 小型本地 VLM 已在合成按钮截图和模拟器弹窗截图试跑；未验证真实 VLM 驱动完整手势。真机及真实 VLM 手势均需单独测试。

回放不会发手势，模型替身不代表真实模型效果。只在专用测试设备验证，不要在个人日常 App 上试跑。

### 在独立 Android 模拟器复测

使用独立、无私人数据的模拟器。准备 Android 28 SDK Platform、Build Tools 35.0.0、JDK，以及已启动的 AOSP Android 模拟器。以下命令构建并安装项目自带的专用测试 App，不需要模型或 API Key：

```sh
bash tests/android/build.sh ./fixture-build
adb -s emulator-5554 install --no-streaming ./fixture-build/fixture.apk
python3 tools/android_acceptance.py --serial emulator-5554 --output ./fixture-results
```

这个复测会在专用 App 内确认一次点击，检查新视频帧读到 `DONE`，并独立用 UIAutomator 和 App 事件计数核对结果；另外检查两个同名按钮时不会点任何一个。只在为本次验证启动的模拟器上执行，因为它会清除该模拟器的 Logcat。仓库中的 Android 模拟器工作流只接受手动触发。

### iOS 测试设备（预览）

[连接 Appium XCUITest](docs/ios-test-device.md)。这是电脑端测试接口，不是独立
iPhone App。单步从授权测试会话取无损截图，并支持 OCR 提案、人工确认一次点击及结果验证；实验自主接口支持 WDA MJPEG 连续观察，但尚不证明通用 iPhone 自动化。
