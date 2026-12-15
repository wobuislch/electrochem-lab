# ElectroChem Lab | 本机源码审阅候选
此目录是 0.5.3 的**源码子集**，供审阅和确认，不是现有项目的完整镜像或可直接发布的发行包。

包含通用桌面工作站（PySide6 分层、比较和样品登记）、桌面分析底层、部分科学计算 API、合成测试和依赖约束。未复制原 Git 历史、旧版启动器、构建脚本、第三方运行时、任何用户工程、数据/导出、内部说明和论文相关材料。专用历史审计、实验登记库迁移 CLI 和只读复核工具不在此包；没有 MS Excel 原生测试。软件许可、项目归属及可见性须在发布前确认。本地产品工程保持不变。

使用有 NumPy/SciPy/Matplotlib/PySide6-Essentials/PyQtGraph 的现有 Windows Python 环境，本目录运行 `python -B -m electrochem_lab.workstation.launch53` 可启动源代码工作站。不要把本目录当作默认启动器，也不要在唯一一份正式科研工程上测试。首先使用合成数据，并设定单独的 `ELECTROCHEM_LAB53_STATE` 和 `MPLCONFIGDIR`。发布前应在选择的目标环境用 `python -B -m unittest discover -s tests -v` 重跑回归。

本目录未设置远程、未初始化 Git、未上传。后续只在新目录用新的 Git 历史管理；先再次核对待提交文件及远程所有者、仓库可见性和提交作者设置，禁止把用户本机的原工程、状态、草稿、案例与图片一起暂存。
