# CiteGuard（引证）

**面向学术论文投稿的证据链引用核查、幻觉风险分诊与格式无损 BibTeX 修订工具。**

[English README](README.md) · [公开评测报告](docs/benchmark-report.md) · [架构与接口契约](docs/architecture.md) · [部署与密钥配置](docs/deployment.md) · [更新日志](CHANGELOG.md)

CiteGuard 在本机纯 Python 环境中直连多个权威学术数据库核验参考文献——**无需安装 Node.js、无需配置大模型 API、无任何外部 CDN 依赖**，支持 Overleaf `.zip`、`.bib`、`.bbl`、`arxiv:<id>`、`openreview:<id>`、PDF 与远程链接，开箱即可完成投稿前全量引文体检，并生成保留原注释、键名与缩进格式的 BibTeX 局部补丁与自动补全。

---

## 2 分钟快速上手（按场景选择入口）

| 使用场景 | 推荐命令 / 入口 | 说明 |
| --- | --- | --- |
| **Overleaf 论文压缩包（最推荐）** | `uvx citeguard check paper.zip` | 自动识别主 `.tex`、仅核查正文实际引用的条目、保留 `.bib` 源码位置 |
| **直接查任意 arXiv / OpenReview 论文** | `uvx citeguard check arxiv:2612.13684v1` | 自动优先拉取 `.bib`/`.bbl` 源码（失败回退 PDF），支持 `openreview:<id>` 与 PDF 链接 |
| **单个 `.bib` 或 `.bbl` 书目文件** | `uvx citeguard check references.bib --format html -o report.html` | 输出可离线发送给导师的单文件 HTML 报告（含风险筛选与字段对比） |
| **一键自动补全缺失字段 / 统一会刊名** | `citeguard enrich references.bib -o fixed.bib --venue-style short` | 仅为高置信度核验条目安全补全 DOI/页码/卷期，支持保留/顶会缩写/全称 |
| **可选正文论断与摘要一致性核查** | `citeguard check paper.zip --check-claims` | 抽取正文引用上下文对比公开摘要，严格锚定原句、不改变原书目风险评级 |
| **批量审计多篇论文（课题组/审稿）** | `citeguard batch p1.zip p2.zip arxiv:2612.13684v1 -o board.html` | 按撤稿/高危/中危降序输出批量排行榜（HTML / MD / CSV / JSON） |
| **无源码 PDF / 纯文本文献** | `uvx --from "citeguard[web]" citeguard serve` | 打开本地工作台（支持可选 GROBID 服务），在步骤 2 预览表删改/合并断行后一键核查 |
| **Git 增量核查 / Pre-commit 门禁** | `citeguard check references.bib --changed-only` | 仅查 `git diff` 改动条目；仓库内置 `.pre-commit-hooks.yaml` (`citeguard-changed`) |
| **GitHub 仓库 PR 自动门禁** | 使用仓库内 `action.yml` (`fail-on: high`) | PR 提交时自动在 `$GITHUB_STEP_SUMMARY` 输出风险分诊汇总表 |
| **AI 编程助手集成（Claude Code / Codex / Antigravity）** | `citeguard mcp` 或安装 `skills/check-citations/SKILL.md` | 让 Agent 直接调用工具核查论文引用并生成安全补丁 |

安装方式（二选一）：

```bash
# 方式 1：免安装直接运行（推荐，需安装 uv）
uvx --from "citeguard[web]" citeguard serve

# 方式 2：pip 安装到当前环境
pip install "citeguard[web]"    # 包含核心 CLI + PDF 提取 + 本地 Web 工作台
pip install "citeguard[mcp]"    # 额外启用 stdio MCP 服务
```

---

## 公开基准评测亮点

所有评测严格采用**无 `OK` 预筛选**机制，详情与复现命令见 [docs/benchmark-report.md](docs/benchmark-report.md)：

- **100 条高难度对抗幻觉集**（6 类逼真幻觉/中间作者偷换/反义词篡改/劫持标识符/撤稿）：**100.0% 召回率（100/100）**，撤稿 100% 检出，离线中位耗时 ~6 ms/条。
- **10 篇 5 学科真实 arXiv 论文采样**（CV / NLP / Robotics / Systems & Security / BioMed & Physics & Math，206 条）：**`FPR@high = 0.49%`**，**`FPR@(high+medium) = 0.97%`**。
- **77 条引文真实论文冷启动实测（`arXiv:2612.13684v1`，零 API Key，`--no-cache`）**：由 `v0.1.0` 的 `10m01s` 加速至 **`1m52s`（5.4× 提速）**，且 **`0 high / 0 medium / 0 NOT_FOUND`**。

---

## 本地 Web 工作台一览

| 桌面端风险分诊视图 | 移动端响应式视图 |
| :---: | :---: |
| ![CiteGuard 桌面端工作台](docs/assets/workbench-desktop.png) | ![CiteGuard 移动端工作台](docs/assets/workbench-mobile.png) |

### 三步工作流设计

1. **导入论文（`ZIP · BIB · BBL · PDF · arXiv · OpenReview`）**：顶部直查栏支持输入 arXiv ID、OpenReview 链接或 PDF 网址一键拉取；本地上传推荐 Overleaf `.zip` 或 `.bib`/`.bbl`（多主 `.tex` 自动提供下拉选择）；点击 **「试用示例」** 零配置直接体验。
2. **核对提取**：进入步骤 2 自动收起导入区并展示来源类型徽章（`arXiv 源码 .bib/.bbl` / `OpenReview PDF` / `GROBID 解析`）；支持新增、删除、将 PDF 断行 **「↑ 合并」** 到上一行。
3. **风险分诊、补全与论断核查**：首屏直达高风险文献卡片（撤稿置顶，按 **疑似捏造 → 疑似拼接/篡改 → 无法判断 → 书目瑕疵 → 未见异常** 排序）：
   - **单轴 5 张分诊卡 + 重复引用折叠提示**：发现重复 DOI / arXiv / 标题引用时在工具栏以紧凑徽章提示主条目；支持折叠无害预印本 `±1` 年差异。
   - **四列结构化字段对比表 & 中文文献支持**：支持中文/CJK 作者分隔符（`、`、`，`）与复姓识别、撤稿状态本地化展示；支持一键展开 **「核查正文论断」** 并排对照正文句与公开摘要原句。
   - **一键「补全 .bib」与修订收敛对比**：支持选择会刊风格（保持原样 / 顶会缩写 / 全称）预览并下载补全 `.bib` / `.patch`；重查后自动在运行详情中展示 `v1 → v2` 风险收敛统计。
   - **一键导出闭环**：导出单文件自包含 HTML 报告、Markdown 报告、修订后 `.bib`、Unified `.patch` Diff、平面可读 CSV 清单及规范 JSON。

---

## 11 大外部学术与资源数据源

CiteGuard 采用分层并发引擎与主机级并发信号量控制，命中权威源后提前早停，未命中时自动触发补充源与二轮补查：

- **通用学术登记库**：Crossref、DataCite、OpenAlex（含撤稿标记 `is_retracted` / `update-to` 检测及摘要聚合）
- **预印本与计算机顶会**：arXiv（`id_list` 批量预拉取 + v1–v5 历史版本）、OpenReview（同时覆盖 v2 与 2023 年前 v1 会议论文）、DBLP、Semantic Scholar、ACL Anthology（按需本地 SQLite FTS5 索引）
- **生物医学与出版图书**：**Europe PMC / PubMed**（含生物医学撤稿标记与摘要）、**Open Library**（ISBN/书名图书核验）
- **开源软件与网页**：GitHub `CITATION.cff` / Releases 元数据（支持 `GITHUB_TOKEN`）、网页结构化元标签（`citation_*` / JSON-LD）、远端 PDF 首页元数据与可选 **GROBID** 服务

---

## 实验室服务器与配额建议

在实验室共享服务器运行、核查 50+ 条参考文献或接入本地 GROBID 服务时，建议配置 `OPENALEX_API_KEY`、`SEMANTIC_SCHOLAR_API_KEY`、`GITHUB_TOKEN`、`CITEGUARD_EMAIL` 与可选 `CITEGUARD_GROBID_URL`，并运行 `citeguard doctor` 检查连通性。详见 [部署与密钥配置指南（docs/deployment.md）](docs/deployment.md)。

> **核查边界说明**：CiteGuard 核心核验的是参考文献元数据与外部权威数据库的一致性及撤稿状态；可选的「正文论断核查」仅基于公开摘要比对，不构成全文判决。风险分级仅用于排序人工复核优先级，不构成学术不端认定。

---

## 许可协议与致谢

本项目基于 [MIT License](LICENSE) 开源。

CiteGuard 最初衍生自 [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier)（MIT License，基于上游提交 `5b4961e` 与 `32df9cf`），随后独立完成了模块化分层重构、并发多源检索、幻觉风险分诊、格式无损 BibTeX 补丁、中英双语报告、本地工作台重设计与 MCP 集成。完整声明见 [NOTICE](NOTICE)。
