# OmniParser 试验：OCR 兜底后的图标定位

PocketDive 通过 `--omniparser http://127.0.0.1:8000` 接入已启动的本机解析服务，走 OmniParser 的 `POST /parse/` JSON 约定，输入 `base64_image`、读取 `parsed_content_list`。仅接受回环地址，不跟随重定向。OCR 唯一命中时不调用该服务；如配置了已知模板，模板优先。无匹配、重复匹配或服务不可用时，不靠图标位置猜测。另行配置了 VLM 时，才走最后的模型路径。即使得到建议，live 模式默认不注入手势。

启动上游服务：以 [Microsoft OmniParser](https://github.com/microsoft/OmniParser) 的部署说明为准，绑定 127.0.0.1；此源码包不自带模型服务或权重。试验采用实际 v2 模型权重，通过一个符合上游 API 约定的独立 CPU 实验服务运行，未额外开启上游内置 OCR，没有验证上游整套部署。权重来自 [OmniParser-v2.0 模型仓库](https://huggingface.co/microsoft/OmniParser-v2.0/tree/f55d0750e5b94db2125ef0b45b0fa4a85ddc59b4)，亲测使用其 icon_detect/model.pt 和 icon_caption/model.safetensors。v2 检测权重附带 AGPL-3.0，caption 权重附带 MIT；不在本项目再分发这些权重。此试验没有评估新版检测器。

已验证：
- 真正运行检测器：萤语的 4 张 Android E2E 模拟器历史截图，检测器每张返回 9–12 个候选框。以 768 尺寸推理，三个热样本检测约 0.20–0.23 秒，另一个样本首轮约 2.99 秒；这不是命中率或持续帧率。
- 检测加描述：聊天页的两个加号都输出 Add。使用 `--target-text 添加 --target-region top-right` 时，CLI 唯一选择右上角 (`797,64`，范围 0..999)；不指定区域时停止。底部另一个加号没有被误选。热态一次检测加描述约 1.69 秒，采用 64×64 裁剪、CPU 3 线程；默认 CPU 预处理在同次环境的另一试验没有在 30 秒内返回，不能用这个数字概括生产延迟。
- 菜单框检测到了，但模型描述成 All Sheets，亮度/主题图标被描述为 Sunrise；未对错误名称硬加别名。面对选择不明，应继续兜底或停止，不应用自动点按。
- 这一轮只在录得的模拟器截图回放，没有对模拟器注入点击，也没有调用付费视觉 API。

例如：

```sh
python pocket_dive.py --video your-synthetic-test-screen.png \
  --target-text 添加 --target-region top-right --omniparser http://127.0.0.1:8000
```
