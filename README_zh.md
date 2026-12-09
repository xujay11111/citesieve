# CiteGuard（引证）

**面向学术论文投稿的证据链引用核查、幻觉风险分诊与格式无损 BibTeX 修订工具。**

[English README](README.md) · [公开评测报告](docs/benchmark-report.md) · [架构与接口契约](docs/architecture.md) · [部署与密钥配置](docs/deployment.md) · [安全与隐私](SECURITY.md) · [参与贡献](CONTRIBUTING.md) · [更新日志](CHANGELOG.md)

CiteGuard 在本机纯 Python 环境中直连 **11 个权威学术数据库** 核验参考文献——**无需安装 Node.js、无需配置大模型 API、无任何外部 CDN 依赖、零遥测上传**，支持 Overleaf `.zip`、`.bib`、`.bbl`、`arxiv:<id>`、`openreview:<id>`、PDF 与远程链接，开箱即可完成投稿前全量引文体检，并生成保留原注释、键名与缩进格式的 BibTeX 局部补丁与自动补全。

---

## 10 秒体验演示

直接使用仓库内置的微型演示论文（`examples/demo_paper/demo_paper.zip`），一条命令体验真实经典文献、捏造 DOI、反义词标题篡改、中间作者偷换、重复引用键、缺失字段自动补全及未引用干扰项过滤：

```bash
# 安装（含 PDF 提取与本地 Web 工作台）
pip install "citeguard[web]"

# 一键核查演示论文并导出可离线查看的单文件 HTML 报告
citeguard check examples/demo_paper/demo_paper.zip --format html -o demo.html

# 或启动零配置本地 Web 工作台交互式体验
citeguard serve
```

> 也支持免安装运行（需 [`uv`](https://docs.astral.sh/uv/)）：`uvx citeguard check paper.zip`

---

## 30 秒按角色选择入口

| 你的角色 | 推荐命令 / 入口 | 核心能力 |
| --- | --- | --- |
| **论文作者 / 研究生** | `citeguard check paper.zip --format html -o report.html`<br>`citeguard enrich refs.bib -o fixed.bib --venue-style short`<br>`citeguard serve` | 自动解析 Overleaf `.zip` 仅核查正文实际引用、5 级幻觉风险分诊、重复引用检测、一键安全补全 DOI/页码/顶会缩写，导出无损 `.bib` / `.patch` |
| **审稿人 / AC / 导师** | `citeguard check arxiv:2612.13684v1`<br>`citeguard check openreview:<id>`<br>`citeguard batch p1.zip arxiv:2612.13684v1 -o board.html`<br>`citeguard check paper.zip --check-claims` | 直接输入 arXiv/OpenReview 编号拉取源码或 PDF、多篇论文批量体检排行榜、可选基于公开摘要的正文论断一致性核查 |
| **AI Agent / CI 维护者** | GitHub Action（`action.yml`，`fail-on: high`）<br>Pre-commit 钩子（`citeguard-changed`）<br>`citeguard mcp` · `skills/check-citations/SKILL.md` | PR 自动引文门禁（输出到 `$GITHUB_STEP_SUMMARY`）、Git 增量提交拦截（`--changed-only`）、标准 stdio MCP 工具与 Agent Skill |

---

## 公开基准与横向对比亮点

所有评测严格执行**无 `OK` 预筛选**原则，完整方法与复现脚本见 [docs/benchmark-report.md](docs/benchmark-report.md)：

### 与上游 `bibtex-verifier` 离线横向对比（100 条高难度对抗集）

使用 `PYTHONPATH=src python scripts/compare_upstream.py` 一键复现（耗时 ~1 秒）：

| 评测维度 | CiteGuard (`v0.2.0`) | 上游 `bibtex-verifier` |
| --- | ---: | ---: |
| **100 条对抗幻觉总体检出率** | **100.0% (100/100)** | 69.0% (69/100) |
| **撤稿论文检出率（16 条）** | **100.0% (16/16)** | 0.0% (0/16) |
| **反义词 / 细微语义篡改（16 条）** | **100.0% (16/16)** | 6.2% (1/16) |
| **伪造 / 劫持标识符（16 条）** | **100.0% (16/16)** | 100.0% (16/16) |

### 跨学科真实论文与实战压力测试

- **10 篇 5 学科真实 arXiv 论文采样**（CV / NLP / Robotics / Systems & Security / BioMed & Physics & Math，206 条）：**`FPR@high = 0.49%`**，**`FPR@(high+medium) = 0.97%`**。
- **77 条引文真实论文冷启动实测（`arXiv:2612.13684v1`，零 API Key，`--no-cache`）**：由 `v0.1.0` 的 `10m01s` 加速至 **`1m52s`（5.4× 提速）**，且 **`0 high / 0 medium / 0 NOT_FOUND`**。
- **实机 LLM 锚定论断核查（`DeepSeek-V4.1-Flash`）**：可选二阶段正文论断核查经实机验证 **100% 摘要原句锚定**；若模型输出未出现在拉取摘要中的伪造引文，引擎自动降级为 `UNVERIFIED`（`GROUNDING_FAILED`）。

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

- **通用学术登记库**：Crossref、DataCite、OpenAlex（含撤稿标记 `is_retracted` / `update-to` 检测及摘要聚合）
- **预印本与计算机顶会**：arXiv（`id_list` 批量预拉取 + v1–v5 历史版本）、OpenReview（同时覆盖 v2 与 2023 年前 v1 会议论文）、DBLP、Semantic Scholar、ACL Anthology（按需本地 SQLite FTS5 索引）
- **生物医学与出版图书**：**Europe PMC / PubMed**（含生物医学撤稿标记与摘要）、**Open Library**（ISBN/书名图书核验）
- **开源软件与网页**：GitHub `CITATION.cff` / Releases 元数据（支持 `GITHUB_TOKEN`）、网页结构化元标签（`citation_*` / JSON-LD）、远端 PDF 首页元数据与可选 **GROBID** 服务

---

## 隐私安全、部署与参与贡献

- **隐私与安全**：纯本地运行、零遥测，内置 `127.0.0.1` 绑定、`X-CiteGuard-Token`、严格 CSP、SSRF/308 重定向防护与流式 ZIP/tar 炸弹拦截。详见 [SECURITY.md](SECURITY.md) 与 [部署与密钥配置指南](docs/deployment.md)。
- **核查边界说明**：CiteGuard 核心核验的是参考文献元数据与外部权威数据库的一致性及撤稿状态；可选的「正文论断核查」仅基于公开摘要比对，不构成全文判决。风险分级仅用于排序人工复核优先级，不构成学术不端认定。
- **参与贡献**：欢迎提交 PR、新增数据源适配器或补充引文边界案例，详见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [docs/architecture.md](docs/architecture.md)。

---

## 许可协议与致谢

本项目基于 [MIT License](LICENSE) 开源。

CiteGuard 最初衍生自 [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier)（MIT License，基于上游提交 `5b4961e` 与 `32df9cf`），随后独立完成了模块化分层重构、并发多源检索、幻觉风险分诊、格式无损 BibTeX 补丁、中英双语报告、本地工作台重设计与 MCP 集成。完整声明见 [NOTICE](NOTICE)。
