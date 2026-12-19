# ElectroChem Lab 5.20｜桌面工作站源码预览

**先读 [5.20 版本说明与评估建议](docs/releases/5.20.md)。** 本版把“下次从此计划继续 → 回到原问题 → 手选新批次 → 保存比较 → 人工复核”接成一条可追溯的路径。这里没有 5.20 Windows EXE 或安装包；旧版曾通过的桌面验收不自动算到本版。

相对上一份 5.17 私有源码快照，本次还纳入 5.18 附件交接列表、5.19 工作表与采集核对。工程保持兼容的 `.ecl5_17` 格式，不会自动迁移旧工程。发布范围仅为通用工作站源码、精选合成测试及说明；不含个人资料、真实数据、实验工程、草稿、源路径、安装包或本地 QA 工具链。

### 给源码审阅者

在具备对应依赖的隔离 Windows 开发环境中，用 `python -B -m electrochem_lab.workstation.launch5_20` 启动**源码界面**。依赖版本见 `requirements-desktop-win64.txt` 和 `requirements-workstation-win64.txt`。选用独立本机设置目录时可设置 `ELECTROCHEM_LAB5_20_STATE` 和 `MPLCONFIGDIR`。只用合成工程或工作副本试用。

在仓库根目录可先运行：

```text
python -B -m unittest discover -s tests -p "test_resume520*.py" -v
```

这组包含 7 个核心测试、3 个控件测试；没有 PySide6 时，控件测试会跳过。
