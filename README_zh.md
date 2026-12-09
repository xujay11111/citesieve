# CiteGuard（引证）

**面向学术论文投稿的证据链引用核查、幻觉风险分诊与格式无损 BibTeX 修订工具。**

[English README](README.md) · [架构与接口契约](docs/architecture.md) · [部署与密钥配置](docs/deployment.md) · [更新日志](CHANGELOG.md)

CiteGuard 在本机纯 Python 环境中直连多个权威学术数据库核验参考文献——**无需安装 Node.js、无需配置大模型 API、无任何外部 CDN 依赖**，开箱即可完成投稿前全量引文体检，并生成保留原注释、键名与缩进格式的 BibTeX 局部补丁。

---

## 2 分钟快速上手（按场景选择入口）

| 使用场景 | 推荐命令 / 入口 | 说明 |
| --- | --- | --- |
| **Overleaf 论文压缩包（最推荐）** | `uvx citeguard check paper.zip` | 自动识别主 `.tex`、仅核查正文实际引用的条目、保留 `.bib` 源码位置 |
| **单个 `.bib` 书目文件** | `uvx citeguard check references.bib --format html -o report.html` | 输出可离线发送给导师的单文件 HTML 报告（含风险筛选与字段对比） |
| **无源码 PDF / 纯文本文献** | `uvx --from "citeguard[web]" citeguard serve` | 打开本地工作台，在步骤 2 预览表中删改/合并 PDF 断行后一键核查 |
| **只查本次 Git 新增或修改的引用** | `citeguard check references.bib --changed-only` | 基于 `git diff` 增量核查，适合投稿定稿阶段快速回归 |
| **导出修订 `.bib` 与 `.patch` 补丁** | `citeguard check references.bib --bib-out fixed.bib --patch-out fixes.patch` | 基于字符 span 原地修改，完整保留原注释、`@string` 宏与排版风格 |
| **GitHub 仓库 PR 自动门禁** | 使用仓库内 `action.yml` | PR 提交时自动在 `$GITHUB_STEP_SUMMARY` 输出风险分诊汇总表 |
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

## 本地 Web 工作台一览

| 桌面端风险分诊视图 | 移动端响应式视图 |
| :---: | :---: |
| ![CiteGuard 桌面端工作台](docs/assets/workbench-desktop.png) | ![CiteGuard 移动端工作台](docs/assets/workbench-mobile.png) |

### 三步工作流设计

1. **导入论文（`ZIP · BIB · PDF · TXT`）**：推荐优先导入 Overleaf `.zip` 或 `.bib`；当压缩包内存在多个候选 `.tex` 主文件时提供交互式下拉选择；点击 **「试用示例」** 零配置直接体验。
2. **核对提取**：进入步骤 2 自动收起导入区；支持新增条目、删除误提取行、将 PDF 断行 **「↑ 合并」** 到上一行；缺失标题/作者/年份以淡琥珀边框高亮提示。
3. **风险分诊与修订**：首屏直达高风险文献卡片（默认按 **疑似捏造 → 疑似拼接/篡改 → 无法判断 → 书目瑕疵 → 未见异常** 排序）：
   - **单轴 5 张分诊卡**：一键过滤对应风险等级，撤稿文献以高警示红色 **「已撤稿」** 徽章置顶。
   - **四列结构化字段对比表**：`字段 | 论文提交 | 数据库来源 | 状态` 高亮差异，支持一键折叠无害预印本 `±1` 年年份差异。
   - **人工复核追踪与外链**：支持搜索标题/键名/作者/DOI/arXiv/年份，一键跳转 DOI、来源页与 Google Scholar，勾选 **「已人工确认」** 实时统计进度。
   - **一键导出闭环**：导出单文件自包含 HTML 报告、Markdown 报告、修订后 `.bib`、Unified `.patch` Diff、平面可读 CSV 清单及规范 JSON。

---

## 多源核验覆盖

CiteGuard 采用分层并发引擎，先并行查询核心权威源并在命中匹配后提前早停，未命中时自动触发补充源与二轮补查：

- **通用学术登记库**：Crossref、DataCite、OpenAlex（含撤稿标记 `is_retracted` / `update-to` 检测）
- **预印本与计算机顶会**：arXiv（含 v1–v5 历史版本与摘要页回退）、OpenReview（同时覆盖 v2 与 2023 年前 v1 会议论文）、DBLP、Semantic Scholar、ACL Anthology（按需本地 SQLite FTS5 索引）
- **开源软件与网页**：GitHub `CITATION.cff` / Releases 元数据（支持 `GITHUB_TOKEN`）、网页结构化元标签（`citation_*` / JSON-LD）、远端 PDF 首页元数据

---

## 实验室服务器与配额建议

在实验室共享服务器运行或核查 50+ 条参考文献时，建议配置 `OPENALEX_API_KEY`、`SEMANTIC_SCHOLAR_API_KEY`、`GITHUB_TOKEN` 与 `CITEGUARD_EMAIL` 环境变量，并可运行 `citeguard doctor` 检查连通性。详见 [部署与密钥配置指南（docs/deployment.md）](docs/deployment.md)。

> **核查边界说明**：CiteGuard 核验的是参考文献元数据与外部权威数据库的一致性及撤稿状态，不核查论文正文论断与引文内容的语义支持关系。风险分级仅用于排序人工复核优先级，不构成学术不端认定。

---

## 许可协议与致谢

本项目基于 [MIT License](LICENSE) 开源。

CiteGuard 最初衍生自 [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier)（MIT License，基于上游提交 `5b4961e` 与 `32df9cf`），随后独立完成了模块化分层重构、并发多源检索、幻觉风险分诊、格式无损 BibTeX 补丁、中英双语报告、本地工作台重设计与 MCP 集成。完整声明见 [NOTICE](NOTICE)。
