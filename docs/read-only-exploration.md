# 多步只读探索

控制器接收查找请求和英文目标名称，逐屏决定打开菜单、滚动或返回。它不接收完整路径、历史截图坐标或设备连接。模型服务在云端测试机的回环地址运行，输入只有文本。目标名由调用者给出，当前测试没有验证从任意口语自动提取终点。

## 接入控制器

`pocketdive_routes.explore.Explorer` 为每项请求保留已经看过的选项、走过的边、滚动方向和访问次数。下面的示例只返回建议，不连接设备。

```python
from time import monotonic
from pocketdive_routes.explore import Explorer, View

def advise(query, target, path, options, deadline):
    return "library"  # 演示离线替身，实测使用 LocalHint

policy = Explorer("Find the archive", "Archive", advise, deadline=monotonic()+15)
page = View(("library", "help"), False, False, "screen-1")
move = policy.decide((), page)
assert move.kind == "open" and move.value == "library"
# 宿主独立确认实际输入和新页面后，才可记录这一步。
inside = View(("archive", "favorites"), False, True, "screen-2")
path = policy.record((), page, move, inside)
assert policy.decide(path, inside).value == "archive"
```

- 宿主从原生层级和截图提取 `View`。标签用 `key` 规范化，签名反映当前可见布局。重复标签、开关、滑块及未通过识别的入口不能提供点击坐标。
- `decide` 返回候选动作。模型给出未见过的入口时，控制器可以继续找。Android 还会核对同一行的副标题，作为入口排序依据。副标题本身没有点击权限。已知同级入口更合适时，需要退回上一层，重新确认入口可见才能打开。展开折叠组不增加页面深度。
- 点击前重新获取原生层级和截图。若原观察失效，先撤销候选动作。输入发送后如果收不到回执，停止该会话，禁止重发。只有 `record` 可以把验证过的新页面记入路径。
- 宿主负责判断是否达到目标。当前实测在终点重新读取控件和截图。要求页面标题时，菜单项不算完成。只读目标允许看到置灰文字，不能据此点击。

## 云端评测

`evals/explore/tasks.json` 和 `plan.md` 保存固定的 12 题及计分规则。每题最多 16 次决策、6 次模型建议，探索时限 340 秒。一次成功至少包含两次经确认的界面变化，滚动和返回也计入。Fossify Clock 第二题从第一题的终点返回。两端系统设置按题从普通入口启动，使用全新云端模拟器，不登录账号，不使用深链。

测试入口是 `.github/workflows/explore.yml`，仅在 `codex/field4-ci-20261230` 测试分支生效。提交标记 `[observe-only] [explore]` 启动两端主测试，追加 `[both-live]` 带上独立的 Android 纠偏和搜索任务。后者单独计分。R1 只注入错误首步。S1 是针对系统搜索的专用流程，只允许在核对焦点和搜索宿主后输入一次固定的 `font`。

每次 CI 上传 `trials.jsonl` 或 `challenges.jsonl`、原始截图、可见控件树及主测试的操作前检查帧。先核对整轮题号、失败记录和输入回执，再复查目标文案、层级及截图。CI 工件保留 7 天。离线单元测试可运行 `python3 -B -m unittest discover -s tests -p test_explore.py`。

该实验依赖每个应用的受审导航词表、原生控件树与英文界面。现有单步 CLI 和测试应用的输入权限保持原样。未授权通用键盘操作、写入设置、账号操作或任意第三方应用自动化。
