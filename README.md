# ElectroChem Lab

## 中文

昨天的实验为什么要重做？图上这个数是哪次采集得到的？ElectroChem Lab 是面向学生和研究者的桌面科研工作站。它从电化学实验入手，让你在本机把研究问题、实验记录和分析结果保存在同一份工程里。

假设你想知道两批样品在同一浓度下的响应是否不同，可以这样用：

1. **实验前**：在首页登记计划、样品和批次，不必先有数据。实验暂停或失败也可以记录，下次打开同一工程时接着做。
2. **拿到数据后**：关联原始采集，选择一段曲线计算响应。比较两批时，软件分别显示实测差值和标曲估计的差值；缺少实测值时不会用估计值填补。
3. **复核结果时**：从一个数值回看已记录的来源，例如工作表、数据列和计算区间。更正实验记录后，可以查看受影响的结果；先前的判断保留为历史记录。

也可以把分析方法用于另一批样品，而不沿用旧样品的身份；需要交接时，再选择结果表或图。第一次体验建议用合成数据。如果打开自己的工程，请先做副本。

## English

Why did an experiment need repeating? Which measurement produced the number in a figure? ElectroChem Lab is a desktop research workstation for students and researchers working with electrochemical measurements. It keeps the research question, lab notes and analysis results together in a project on your computer.

Suppose you want to know whether two batches respond differently at the same concentration:

1. **Before measuring**, record the plan, samples and batches. No data is needed to start. If a run fails or you pause it, record what happened and reopen the same project to pick up where you left off.
2. **Once you have data**, link the measurements and select a time window on a curve. The batch comparison shows the difference between measured responses separately from the difference predicted by the calibration curves. It leaves missing measurements blank.
3. **When checking a result**, trace a number back to its recorded source, such as the worksheet, column and time window. If you correct an experiment record, you can see which results it affects without losing the earlier interpretation.

You can also reuse a method on another batch without carrying over the previous sample identities, and choose which result tables or figures to hand over. Try the workflow with synthetic data first. If you use an existing project, open a copy.

## 从源码启动 | Run from source

**6.0 R7 是源码候选预览版，不是 Windows 安装包。** 以下命令面向 Windows x64 和 Python 3.14，在仓库根目录的 PowerShell 中运行。首次安装依赖通常需要联网；之后可离线使用。

**6.0 R7 is a source preview, not a Windows installer.** With 64-bit Windows and Python 3.14, run these commands in PowerShell from the root of the repository. Installing the dependencies usually requires internet access; the workstation can then run offline.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-desktop-win64.txt -r requirements-workstation-win64.txt
.\.venv\Scripts\python -B -m electrochem_lab.v60.rounds_app
```

默认进入空白工程。本版测试使用合成数据，不包含真实实验数据。R7 尚未完成第二台实体电脑验证或连续多日的日常科研试用。

The app starts with a blank project. Its tests use synthetic data; real experimental datasets are not included. R7 has not yet been validated on a second physical computer or in a multi-day research trial.

[版本说明与验证范围（中文） | Release notes and validation scope (Chinese)](docs/releases/6.0-r7.md)
