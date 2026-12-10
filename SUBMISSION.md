# 作品说明

赛题：Q1「科研示意图生成与编辑」（可编辑、可溯源的关系示意图生成）
作者：hdciabichb ｜ 公开作品：<https://github.com/hdciabichb/q1-editable-relationship-schematic>

本题未强制要求 `SUBMISSION.md`，此文件按"好任务 / 好作品 / 好效果"的结构自愿提交，内容只陈述实际实现与本机实测事实，不含平台正式评测结果。

## 好任务：题目边界是否清晰、可判

"画一张示意图"本身不可判。可判的是四件事：图和材料对得上、图上每个元素能退回原文、交出去的源文件还能改、导出件是真的渲染过。`schematic-loom` 把四件事写成结构约束，而不是提示词里的愿望：

- **对得上**：内容先落成 `Figure IR`（节点/边/分区/面板 + `rules/` 下的结构闸门），由它统一渲染；渲染器不补造基因名、数值或关系，材料里没有的东西不会出现在图上。
- **退得回**：每个节点和边带 `locator`（文件 + 行号），`build.py` 把 IR 里的定位逐条回到真实文件做**逐字**复核，`result.json.validation.locators` 给出 `matched / mismatched / unverifiable`。否定句（不 / 并未 / does not）只进 `uncertainty`，绝不画成肯定箭头。
- **改得动**：SVG 按七个命名图层输出（`entities` / `edges` / `edge-labels` / `bands` / `band-labels` / `panels` / `relation-labels`），文字是真 `<text>` 不是转曲路径，端点由矩形边界求交，箭头不被框盖住。
- **真导出**：PNG 从画布缓冲一次写出并回读核对像素与 DPI，PDF/EPS 校验页头与尺寸，`export_check.overall` 才是最终结论——不看"文件存在"就宣布成功。

不适用的部分（统计推断、海报插画、位图美化、论文写作）在 `SKILL.md` 里明确排除。

## 好作品：资源是否齐全、可独立使用

| 要素 | 实现 |
|---|---|
| 入口 | `SKILL.md` 合法 YAML frontmatter（`name: schematic-loom` / `description`），含中英文触发词，覆盖"通路图 / 机制图 / 技术路线图 / 可溯源 / 可继续编辑 / 按期刊参数导出" |
| 流程 | 两条入口：`build.py`（已有 Figure IR 直接渲染）与 `bootstrap.py`（从 `case.json` + 材料自动起草 IR 再渲染），均可跨工作目录调用 |
| 契约 | `case.json.output_contract` 逐字保留在 `result.json`，并映射到真实产物；契约里写明的目标文件名（`figure03.svg` 等）会被遵守；契约结构异常（列表/字符串）也不会炸管线 |
| 代码 | 8 个纯 Python 模块（`ir` / `layout` / `prims` / `svg_out` / `raster_out` / `chart` / `check` / `build`）+ 自动起草器，只依赖 `matplotlib` / `numpy` / `Pillow` |
| 文档 | `README.md`、`SKILL.md`、`docs/VALIDATION.md`（13 行场景矩阵实测）、`docs/LIMITATIONS.md`（明确写不会做什么）、`CHANGELOG.md` |
| 示例 | `examples/minimal`（手写 IR）与 `examples/data_panel`（真实 CSV 子图），合成材料，标注"仅为自测用例" |
| 测试 | 63 项回归测试，覆盖结构闸门、折行、契约映射、溯源逐字复核、CJK 字体、PNG/TIFF 色彩模式、面板划分 |

## 好效果：效果是否有证据支撑

本机实测（Windows / Python 3.13，记录见 `docs/VALIDATION.md` 与 `CHANGELOG.md`）：

- **回归**：`python -m unittest discover -s tests` → 63 项，全绿（1 skip：容器无 `pdftotext`）。
- **交付物**（`examples/minimal`）：SVG 180×110 mm、7 个命名图层（含空的 `relation-labels` 层）、29 个 `<text>`、26 个 `data-source-locator`；PNG 2126×1299 RGB / 300 dpi；PDF MediaBox 180×109.98 mm、3 个嵌入字体；`export_check.overall = pass`，`geometry_lint` 0 error。
- **中文材料**（6 句：结合 / 激活 / 转运入核 / 否定）：`status = success`，溯源 16/16 逐字匹配，中文标签无豆腐块。
- **中文 + 长表 CSV**（`group,day,mean,sd`，180×200 mm 双面板）：长表透视为"每个条件一个系列"并配对误差列，`status = success`，9/9 溯源。
- **降级如实报**：60×40 mm 极小画布、89 mm 单栏放 8 连级通路 → 状态降为 `partial` 并给出 `canvas_overflow` / `text_overflow`，不会重叠硬画；同一预设下 4 连级通路为 `success`。JPG（无写出器）、非法 IR（边指向不存在的节点）同样给出明确的失败/缺格结论。

**没有做、也不会声称的**：没有平台正式案例的运行结果，因此不宣称"相对基础 Agent 提升 X%"或任何未实测的量化收益；容器里没有 CJK 字体时如实记录在导出报告里，不假装中文已渲染。

## 交付边界

提交包只含 UTF-8 文本资源（含 SVG / JSON 等文本产物），不含 PNG / PDF 等二进制成品；真实图稿与导出件由评测器运行时在输出目录生成。本仓库不携带任何历史会话轨迹。
