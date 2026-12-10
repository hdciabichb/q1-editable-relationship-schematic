---
name: schematic-loom
description: "从科研材料生成或修改可编辑的关系示意图（信号通路、机制、分区、流程、含真实数据的子图），产出带命名图层与来源定位的 SVG/PNG/PDF/TIFF/EPS、导出检查报告和保留原 output_contract 的 result.json。支持中文材料与中文标签，自动选择 CJK 字体。当任务要求绘制、重绘或修订科研示意图、通路图、机制图、技术路线图，或要求图中元素可溯源、可继续编辑、按期刊参数导出时使用。不用于统计计算、海报插画、位图美化或论文写作。"
version: 1.3.0
license: MIT
---

# schematic-loom｜可溯源的可编辑科研示意图

这个 Skill 把「从材料里读到的科学内容」和「画在纸上的几何」分成两层：先写一份 **Figure IR**（结构化、带来源定位、可校验），再由同一个显示列表渲染 SVG / PNG / PDF，最后**把写出去的文件重新读回来检查**。IR 是唯一契约；渲染器不判断生物学对错，因此不会替你补造基因名、数值或关系。

交付的是能被 Agent 实际加载并运行的 Skill 与文本资源，**不是任何案例的预制答案**。本目录下的 `examples/` 只是自测用例，不是平台正式案例的运行结果。

---

## 1. 触发与任务边界

**应当使用**：任务要求从文字/表格材料提取实体与关系并生成或修改示意图；要求图例与数据一致；要求箭头方向、抑制/激活、上下游层级正确；要求源文件可继续编辑、文字可选中、图层可分离；要求按指定画布/分辨率/字体/格式导出并核验。

**不应使用**：统计方法选择或数值统计推断、海报封面、艺术插画、一般图像美化、论文正文写作、文献综述；也不用于把位图当作唯一可编辑成果。

**关键约束**：图中每一个实体和每一条关系都必须有 `source` + `locator`。渲染器会重新打开源文件核验定位；找不到材料、读不到数据、导出失败时如实降级状态，不编造。

## 2. 输入契约

评测容器中的原始输入为 `/input/case.json`、`task.md` 及随题材料；工作目录 `/app/work`，成果目录 `/app/output`。本 Skill 不假设当前工作目录，所有路径可用绝对路径传入。

- `case.json` 的 `output_contract` 字段**原样保留**在 `result.json`（无论它是字典、列表还是字符串），`case_id` 原样保留。
- 材料可以是 `*.txt / *.md / *.csv / *.tsv / *.pdf`；`task.md` 是任务书、不是证据，不作为 source 参与抽取。数值子图读取真实 CSV 单元格。PDF 在容器有 `pdftotext` 时自动转文本；没有该工具时，用 Agent 自己的 PDF 阅读能力提取文字存为 `/app/work/materials/*.txt`，再交给 bootstrap。
- CSV 支持两种布局：宽表（每列一个系列）与长表（`group/day/mean/sd` 这种「条件 + 时间 + 测量 + 误差」四列）。长表会被透视为「每个条件一个系列」，误差列按行配对，不会把条件列错画成第二个系列。
- 图标题优先取 `case.json.title`；`task.md` 里的 `# 任务` 之类标题与「请画出…」指令句不会被当作图题，中文材料回退为「信号通路示意图」。
- 材料可以是中文、英文或中英混合；中文关系词（激活/抑制/磷酸化/转运/结合/降解…）、「B被A抑制」被动语态、「A激活B，并促进C」式主语延续、否定句（不/并未/does not）都会按语义处理：否定句不画箭头、只记 `uncertainty`。中文标签自动切换到可用的 CJK 字体。
- 若 `output_contract` 任何位置写明了目标文件名（如 `figure03.svg`、`{"file": "fig3.png"}`），产物就按契约里的名字写出；`result.json` 同时保留契约逐字原文与实际文件名。
- Figure IR 可以是顶层简写（`nodes`/`edges`/`groups`）或 `panels` 多子图；两种都会被规范化为面板列表。

## 3. 调用流程（两条路径）

### 路径 A：从材料自动起草（推荐作为第一步）

```bash
python bootstrap.py --input /input --out /app/output --work /app/work
```

`bootstrap.py` 读取材料、抽取实体与关系线索、写出 `figure_ir.json`，并**默认继续调用 `build.py` 出图**。它保证永不交出空 IR：即使一个实体都没抽到，也会写出一个明确标注「material not parsed」的占位节点，并把 `uncertainty` 标记为 `extraction_failed`，`result.json` 状态降为 `partial`。用 `--no-build` 可以只产出 IR 供人工修订。

> 自动抽取是基于规则词典的**草案**，不是科学结论。请人工核对方向与关系类型后再定稿，尤其是被动语态、否定句和「转运到某处」这类句子；中文材料请重点核对「被」字句、跨句指代与否定表达（草案对否定句只记不画）。

### 路径 B：Agent 写定 Figure IR 后精确出图（推荐作为最终交付）

```bash
python build.py --ir /app/work/figure_ir.json --input /input --out /app/output
```

`build.py` 的固定顺序是：**加载 → 应用预设 → 规范化 → 校验 → 几何布局与 lint → 渲染 → 回读导出检查 → 状态门禁 → 写 result.json**。几何在落盘前检查，导出报告由重新读取磁盘上的文件生成，`success` 不可能盖在失败的检查之上。

### 修改已有图

改 `figure_ir.json`（增删节点、改 `direction`/`rel`/`evidence`、调 `groups[].members`、换 `style.palette` 或 `journal`），再重跑同一条 `build.py` 命令即可。SVG 是确定性的：同一份 IR 重复构建得到逐字节相同的 `figure.svg`。

## 4. 输出契约

`/app/output` 下固定生成 7 个文件（`exports` 请求 TIFF/EPS 时另加 `figure.tiff`/`figure.eps`）：

| 文件 | 内容 |
| --- | --- |
| `figure.svg` | 可编辑源文件：`inkscape:label` 命名图层（`canvas`/`compartments`/`relations`/`entities`/`relation-labels`/`legend`/`title-and-panels`）、`<text>` 活字、每个元素带 `data-source-*` 定位属性 |
| `figure.png` | 真实栅格预览，像素数 = mm ÷ 25.4 × dpi，带 DPI 元数据 |
| `figure.pdf` | 矢量导出，含文字层与正确 `/MediaBox` 页面尺寸 |
| `validation.json` | IR 校验结果 + 溯源定位复核（checked / matched / mismatched / unverifiable） |
| `export_report.json` | 从磁盘回读的每个格式的尺寸、DPI、字体、最小字号、色彩模式、图层与活字检查 |
| `provenance.json` | 元素映射表（元素 → 来源 + 定位 + 包围盒）、源文件 SHA-256、画布/DPI、改动记录 |
| `result.json` | 保留 `case_id` 与原 `output_contract`（逐字原文 + 映射到实际文件），另记 status、`requested_status`、validation、geometry_lint、export_check、sources、uncertainty、limits、notes |

状态码只有 `success` / `partial` / `failed` / `not_attempted`。

## 5. 方法要点（相对朴素画法的改进）

1. **语义方向而非渲染开关**：`direction: forward|reverse|bidirectional|none` 表示材料陈述的方向；`reverse` 会让布局的层级排序也翻转，避免「图看着顺、科学上是反的」。
2. **边界锚定布线**：连线端点由 `_slab_exit()` 求矩形边界交点，不是节点中心；箭头/抑制横杠画在**边界外**，且 `edges` 图层在 `entities` **之上**（顺序由显示列表统一，SVG 与 PNG 一致）。
3. **绕障与几何 lint**：候选直线/弧线/折线按「穿越他节点次数 + 长度」打分；落盘前独立复查节点重叠、节点越出分区、连线穿框、标签压节点/压线/压分区边框。
4. **标签避让**：沿路径采样多个位置与法向偏移，按遮挡代价选最优槽位；代价仍过高时写 `label_forced` 警告而不是硬塞。
5. **证据强度可见**：`established`(实线) / `proposed`(长虚线) / `conflicting`(点线) 由图例说明，假说不会看起来像定论。
6. **数据只从表里来**：数值子图逐单元格读 CSV，缺格留空并告警，声明了不存在的列直接报错，绝不插值或补数。
7. **单一显示列表 → 多后端**：SVG、Matplotlib 栅格/PDF 与 TIFF/EPS 消费同一组 primitives，从结构上避免「预览和源文件不一致」。
8. **中英双语材料**：中文关系词与「被」字被动句参与草案抽取；「A激活B，并促进C」式主语延续与「随后抑制C」式过渡词指代正确挂到主语；否定句（不/并未/does not）只记 `uncertainty`、绝不画成肯定箭头；「A与B结合」抽取为结合边，随后更具体的「A激活B」会升级该边而不是并排再加一条箭头。中文标签按**字形覆盖**（真实 cmap，不是字体名）自动切换到容器内可用的 CJK 字体，`Noto Sans SC` / `SimHei` / `Microsoft YaHei` 都能命中；折行按脚本区分——中文按字断行，`EGFR`、`DUSP6`、`p-ERK` 这类拉丁词永不拆开。
9. **契约不炸管线**：`output_contract` 无论是字典、列表还是字符串，`result.json` 都会逐字保留原文并映射实际产物文件；格式词优先于泛化词（`vector_export` 指向 PDF，不会误指 `export_report.json`），契约里写明的目标文件名（figure03.svg 等）会被遵守；默认 PNG 的 DPI 跟随画布，写入与检查永不打架。
10. **分区框贴合内容**：分区高度按内容计算（最多 1.18 倍呼吸空间），整组垂直居中，不再为了「填满画布」把一行节点撑成 1.4 倍高的空框。

完整规格见 `docs/IR_SPEC.md`，流程见 `docs/WORKFLOW.md`，异常处置见 `docs/ERROR_HANDLING.md`。

## 6. 异常处理与状态门禁

| 情况 | 行为 |
| --- | --- |
| IR 校验失败 | `failed`，不渲染任何图，`reason` 说明原因 |
| 引用了未声明的 source、关系词越界、无向关系却给了方向、组成员不存在、分组成环 | `failed`（在 `validation.json` 列出逐条错误） |
| 材料缺失 / CSV 缺列 / 所有数值为空 | 对应面板不画，报 lint error，`partial` |
| 材料中的否定句（不激活/does not inhibit 等） | 不画箭头，`uncertainty` 记录「negates …」；肯定与否定不混淆 |
| 画布过小、节点重叠、连线穿框、出界 | 图仍生成但 `geometry_lint.errors` 非空，`partial` |
| 列宽压缩后标签放不下 | 标签按最终列宽折行；仍放不下时 `text_overflow`，`partial` |
| 请求 JPG（本 Skill 无写入器） | `export_report.json` 记 `fail`，不生成替代文件，`partial` |
| 请求 TIFF/EPS | 正常生成 `figure.tiff`/`figure.eps` 并回读检查；TIFF 是唯一能真实存 CMYK 的栅格 |
| 标签含中文、声明的字体不含 CJK 字形 | 按字形覆盖自动切换容器可用的 CJK 字体（Noto Sans CJK / Noto Sans SC / SimHei / 微软雅黑…），`result.json.notes` 记录；只有细体可变字体时给栅格预览描边补偿，PDF/SVG 仍是可选中的真文字 |
| 标签过长、列宽过窄 | 中文按字折行、拉丁词整体换行；仍放不下时 `text_overflow`，`partial`，绝不把 `EGFR` 拆成 `EGF`+`R` |
| 材料是 PDF | 容器有 `pdftotext` 时自动转文本；没有时按 SKILL.md 第 2 节用 Agent 工具提取后另存 .txt |
| 字体缺失 | SVG 仍声明缺失字体名，导出报告如实记录；请改用容器可用字体 |
| 请求 CMYK | PDF 按意图处理，TIFF 可存 CMYK，PNG 保持 RGB 并在报告里注明「PNG 无 CMYK 编码」 |
| 自动抽取失败 | 写占位节点 + `extraction_failed`，`partial` |
| `result.json` 声称 `success` 但任一检查失败 | 状态门禁强制降为 `partial` |

## 7. 最小调用示例（**只是示例，不是正式案例结果**）

`examples/minimal/` 是一份合成材料与对应的手写 IR：

```bash
python build.py --ir examples/minimal/figure_ir.json \
                --input examples/minimal --out /tmp/loom-demo
```

`examples/data_panel/` 演示含真实 CSV 数值的子图。两者只用于自测与说明，材料是虚构的合成文本，不代表任何真实生物学结论，也不得当作平台案例输出提交。

## 8. 限制

- 渲染器不检查生物学正确性；IR 写错，图就照着错。科学判断由写 IR 的 Agent/人负责。
- 文本宽度是估算的，节点框可能略宽于严格需要；缩印后请人工复核字号。
- 无 JPG 写入器；该格式会被如实报缺。SVG/PNG/PDF/TIFF/EPS 为受支持集合。
- 自动抽取是规则词典式草案，对复杂句法、否定、隐式因果会漏判，中文长句、罕见动词与无主语从句会漏连或记入 `uncertainty`，必须人工复核。
- 不处理位图素材、照片、三维结构或化学结构式。
- CJK 字体依赖容器实际安装的 Noto Sans CJK 系；容器没有时中文标签会如实告警而不是假装成功。

## 9. 自查清单

1. `python -m unittest discover -s tests -v` 全绿（当前 63 项）。
2. `result.json` 的 `case_id` 与原 `output_contract`（`output_contract` 字段逐字原文）一个不少。
3. `export_report.json` 中每个格式都是 `pass`；有 `fail` 时 status 必须是 `partial`。
4. `validation.json` 的 `locators.mismatched` 为空；`unverifiable` 要逐条解释。
5. 用 Inkscape / 浏览器打开 `figure.svg`，确认文字可选中、图层可分离、箭头在框外。
6. 把 `figure.png` 缩到目标栏宽，确认最小字号仍可读；中文图确认没有豆腐块。

## 10. 文件索引

`prims.py` 几何原语 · `ir.py` 词表/规范化/校验/状态门禁/CJK 字体选择 · `layout.py` 布局与几何 lint · `svg_out.py` / `raster_out.py` 多后端 · `chart.py` 数据子图 · `check.py` 导出回读检查 · `bootstrap.py` 自动起草（中英文/PDF/CSV） · `build.py` 主流程 · `rules/` 可编辑词表/色板/导出预设 · `schema/figure_ir.schema.json` 结构校验 · `docs/` 方法与证据 · `tests/` 回归测试。
