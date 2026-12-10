# schematic-loom

从科研材料生成 **可编辑、可溯源、导出可核验** 的关系示意图。一个 Skill，一套纯文本资源，无网络调用、无二进制提交件。

> 本仓库/目录是 Skill 本身。`examples/` 是合成自测用例，不是任何比赛的正式案例答案或运行结果。

## 为什么单独做一套

朴素画法常见的三个失败：连线端点取节点中心导致箭头被框盖住、边标签压在线上、导出检查只看文件是否存在就宣布成功。`schematic-loom` 把这三件事变成结构约束：

- 端点由矩形边界求交得到，标记画在框外，`edges` 层在 `entities` 层之上；
- 标签沿路径搜索候选槽位并按遮挡代价打分，放不下就告警；
- 导出报告由**重新读取写出的文件**生成，状态门禁不允许 `success` 覆盖任何失败检查。

v1.1 增加：中文材料与中文标签全链路支持（关系词、被动句、CJK 字体自动选择、标签按列宽折行）、TIFF/EPS 写入与回读检查、PDF 材料（容器有 `pdftotext` 时）、图文混合多面板、任意类型的 `output_contract` 都不会中断出图。

v1.2 增加：否定句绝不画成肯定箭头（中英文）、「A激活B，并促进C」「随后抑制C」式主语延续、转运目标成节点（「转运进入细胞核」）、契约中写明的目标文件名（figure03.svg 等）被遵守。

v1.3 增加：CJK 字体按**字形覆盖**选择（`Noto Sans SC` 这类不带 “CJK” 字样的字体也能命中，中文不再变豆腐块）；拉丁词（EGFR/DUSP6）折行时不拆开；`vector_export` 正确映射到 PDF；合成节点 id 不再造成假的溯源不匹配；长表（`group,day,mean,sd`）透视为每个条件一个系列并配对误差列；图标题不再取 `# 任务`；分区框贴合内容；PNG/TIFF 从画布缓冲一次写出（修掉 Windows 上改写被占用文件失败导致 TIFF 存成 RGBA）。

## 快速开始

环境：Python 3.9+，依赖见 `requirements.txt`。

```bash
pip install -r requirements.txt

# 1) 从材料自动起草并出图
python bootstrap.py --input examples/minimal --out /tmp/loom-auto \
                    --work /tmp/loom-work

# 2) 人工修订 IR 后精确出图
python build.py --ir examples/minimal/figure_ir.json \
                --input examples/minimal --out /tmp/loom-manual

# 3) 跑回归测试
python -m unittest discover -s tests -v
```

评测容器路径（题面约定，本机不必改成这样）：

```bash
python bootstrap.py --input /input --out /app/output --work /app/work
python build.py     --ir /app/work/figure_ir.json --input /input --out /app/output
```

所有脚本都从**自身所在目录**导入模块，可用绝对路径从任意工作目录调用；`--input` 用于解析 IR 里的相对源文件路径。

## 依赖与字体

| 依赖 | 用途 | 缺失时 |
| --- | --- | --- |
| `matplotlib` | PNG / PDF / EPS / TIFF 后端、文字度量 | 无法生成栅格与矢量导出，导出检查报 fail |
| `Pillow` | PNG/TIFF 回读校验（像素、DPI、色彩模式、非空白率） | PNG/TIFF 检查报 fail |
| `pdftotext`（可选，poppler 附带） | PDF 材料转文本 | PDF 材料转由 Agent 提取文字存 .txt（见 SKILL.md 第 2 节） |
| `jsonschema`（可选） | 用 `schema/figure_ir.schema.json` 做结构预检 | 不影响运行，语义校验仍由 `ir.validate` 完成 |
| 标准库 | JSON / CSV / XML / 其余全部逻辑 | — |

字体默认 `DejaVu Sans`，随 Matplotlib 提供，无需额外安装。若把 `style.font_family` 改成别的字体，**必须先在该环境安装对应字体**，否则栅格文字度量会回退、字宽估算与 SVG 活字可能不一致；`export_report.json` 会如实记录声明的字体名。**含中文的图**会自动改用容器可用的 Noto Sans CJK 系字体（`result.json.notes` 记录实际选择），SVG 的字体栈同时写 CJK 与 Latin 回退，两边打开都不会缺字。SVG 保留活字 `<text>`，可换字体继续编辑。

## 命令行参数

### `build.py`

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--ir` | 必填 | Figure IR 的 JSON 路径 |
| `--input` | `/input`（存在时） | 材料目录；用于 `case.json`、`output_contract` 与相对源路径解析 |
| `--out` | `/app/output` | 成果目录 |
| `--status` | `success` | 期望状态，取值 `success/partial/failed/not_attempted`；会被状态门禁下调 |

### `bootstrap.py`

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--input` | `/input` | 材料目录 |
| `--out` | `/app/output` | 成果目录 |
| `--work` | `/app/work` | 中间目录，写 `figure_ir.json` |
| `--no-build` | 关 | 只写 IR，不渲染 |

## 输出文件

`/app/output`（或 `--out`）固定 7 个文件：`figure.svg`、`figure.png`、`figure.pdf`、`validation.json`、`export_report.json`、`provenance.json`、`result.json`；`exports` 请求 TIFF/EPS 时另加 `figure.tiff`/`figure.eps`。逐项说明见 `SKILL.md` 第 4 节与 `docs/PROVENANCE.md`。

`result.json` 由 `build.py` 先写好自身字段，再按 `case.json` 的 `output_contract` 做「字段名→实际产物」映射，并把契约**逐字原文**保存在 `output_contract` 字段；`case_id` 保留原值。契约即使是列表或字符串也不会中断出图。契约任何位置写明的目标文件名（如 `figure03.svg`、`{"file": "fig3.png"}`）会被递归识别并遵守——产物按契约里的名字写出。

## 可复用资源

`rules/` 下的三份 JSON 是**代码真实读取的输入**，不是文档附件：

| 文件 | 读取位置 | 改它能改变什么 |
| --- | --- | --- |
| `rules/relations.json` | `ir.reset_vocabulary()`，模块加载与每次构建前 | 关系词表、方向性、标记形状、颜色、节点角色配色、证据线型 |
| `rules/palettes.json` | `ir.apply_preset()`，当 IR 指定 `style.palette` | 整套配色（`colorblind_safe` / `print` / `high_contrast`） |
| `rules/journals.json` | `ir.apply_preset()`，当 IR 指定顶层 `journal` | 画布尺寸、字号、线宽、默认导出组合（`single_column` / `double_column` / `slide` / `poster`） |

规范优先级：**案例契约 > IR 显式字段 > 预设 > 内置默认**。`apply_preset` 每次先重置词表，因此不同图的配色不会互相串。

> `journals.json` 里是通用工程参考值，不是任何出版社的官方规格；正式投稿请核对目标期刊最新制图指南。

`schema/figure_ir.schema.json` 提供 Draft 2020-12 结构校验；语义校验（成员存在、方向合法、定位存在、未声明来源等）由 `ir.validate` 完成，两者互补。

## Figure IR 速查

```json
{
  "case_id": "example-synthetic-mapk",
  "title": "Synthetic MAPK cascade (example only)",
  "journal": "double_column",
  "canvas": {"width_mm": 180, "height_mm": 110, "dpi": 300},
  "style": {"palette": "colorblind_safe", "font_family": "DejaVu Sans"},
  "exports": [{"format": "svg"}, {"format": "png", "dpi": 300}, {"format": "pdf"}],
  "sources": [{"id": "mat", "kind": "text", "path": "material.txt"}],
  "nodes": [
    {"id": "EGFR", "label": "EGFR", "role": "protein", "source": "mat", "locator": "L2"}
  ],
  "groups": [{"id": "g1", "label": "Membrane", "members": ["EGFR"]}],
  "edges": [
    {"id": "e1", "from": "EGFR", "to": "RAS", "rel": "activates",
     "direction": "forward", "evidence": "established",
     "source": "mat", "locator": "L3", "label": null}
  ],
  "uncertainty": []
}
```

- 多子图用 `panels: [...]` 数组，每个面板有自己的 `nodes/edges/groups/data/label`。
- 数值子图：`panels[i].data = {"csv": "data.csv", "x": "condition", "series": [{"name": "...", "column": "...", "error_column": "..."}], "chart": "bar"}`。
- 归属只在 `groups[].members` 声明一次，节点不重复写父分组，二者不会不一致。
- 完整字段说明见 `docs/IR_SPEC.md`。

## 测试与自查

`tests/test_loom.py` 覆盖：IR 校验、边界锚定、层级排序、标签避让、导出尺寸/DPI/活字/图层、EPS/TIFF 写入与回读、默认 PNG DPI 跟随画布、确定性与幂等重建、状态门禁（含伪造 `success` 被拦截）、列表/字符串契约不中断出图、中文关系抽取与 CJK 字体、PDF 材料、图文混合多面板、数据子图缺列、autopilot 抽取质量与空输入、溯源定位复核、规则文件一致性。

```bash
python -m unittest discover -s tests -v
```

另可运行 `docs/VALIDATION.md` 记录的端到端场景清单（手工 IR、自动起草、多子图、数据子图、边界用例、空输入、跨工作目录调用）。

## 参赛提交备忘（郑州大学第二期 · 01 题）

- 提交的是本目录（`SKILL.md` 在包根目录），不是 `examples/` 的预跑结果。
- 加分项：**根目录放 `GITHUB_URL.txt`**，第一行为无需登录即可打开、能找到本题作品的 GitHub 链接；提交前用未登录窗口核验。
- 提交资源只含 UTF-8 文本文件，总数 ≤ 50、单文件 ≤ 500KB、总量 ≤ 2MB、无符号链接；运行期生成的二进制成果不属于提交资源。

## 维护

- 改词表/配色/预设：只改 `rules/*.json`，无需改 Python；`tests` 里有断言保证 JSON 与运行时词表一致。
- 加导出格式：在 `build.py` 增加 writer，并在 `check.py` 增加对应的回读检查；记得同步 `ir.UNSUPPORTED_EXPORTS`。
- 加关系类型：在 `rules/relations.json` 增条目（`directed` / `marker` / `color`），`_marker()` 需支持其 marker 形状。
- 版本号在 `SKILL.md` frontmatter 与 `build.SKILL_VERSION` 同步；改动记入 `CHANGELOG.md`。
- 详见 `docs/MAINTENANCE.md`。

## 局限

见 `SKILL.md` 第 8 节与 `docs/LIMITATIONS.md`。最重要一条：**渲染器不校验科学正确性**，它只保证「图上画的与 IR 写的一致，且每个元素都能指回材料」。

## 许可

本实现为原创，采用 MIT 许可，见 `LICENSE`。第三方库许可见 `THIRD_PARTY_NOTICES.md`。
