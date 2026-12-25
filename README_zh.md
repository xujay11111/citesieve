# 引筛 · CiteSieve

[![CI](https://github.com/xujay11111/citesieve/actions/workflows/ci.yml/badge.svg)](https://github.com/xujay11111/citesieve/actions/workflows/ci.yml)　[English](README.md) · [复测记录](docs/stage4-validation.md) · [隐私说明](SECURITY.md) · [反馈引用问题](https://github.com/xujay11111/citesieve/issues/new?template=citation_edge_case.md)

**DOI 能打开，论文题名也可能写错。** 引筛可以读取 BibTeX、LaTeX、Overleaf 压缩包和 PDF，逐条对照学术来源，标出题名、作者、年份和标识符的差异，并提示撤稿记录。

![人为修改的演示引用，DOI 与来源一致，题名却多了两个词](docs/assets/demo-zh.png)

## 本机试用 · 0.3.0 Beta 1

准备 Python 3.10 或更新版本和 Git，在虚拟环境中运行以下两条命令。

```bash
python -m pip install "citesieve[web] @ git+https://github.com/xujay11111/citesieve.git@main"
citesieve serve
```

打开终端显示的本地地址，点击 **查看完整示例 → 逐条复核**，选择 `he2016unsupervised`。对照[来源记录](https://doi.org/10.1109/CVPR.2016.90)，看题名里多出的 *without Supervision*。示例故意改动了部分引用，查看时无需联网查询。

实时核查会向外部来源发送书目信息，默认不需要大模型。遇到风险提示，请先对照原文检查提取结果，尤其是 PDF。标记只用于安排复核顺序，不能据此认定学术不端。

[更新日志](CHANGELOG.md) · [公开评测](docs/benchmark-report.md) · [部署与密钥](docs/deployment.md) · [架构](docs/architecture.md) · [参与贡献](CONTRIBUTING.md)

<details>
<summary>查看工作台操作动图和命令行用法</summary>

![内置演示，含人为修改的引用](docs/assets/review.gif)

在仓库根目录运行以下命令，联网查询后导出可离线查看的 HTML 报告。

```bash
citesieve check examples/demo_paper/demo_paper.zip --lang zh --format html -o demo.html
```

</details>

## 30 秒按角色选择入口

| 你的角色 | 推荐命令 / 入口 | 核心能力 |
| --- | --- | --- |
| **论文作者 / 研究生** | `citesieve check paper.zip --format html -o report.html`<br>`citesieve enrich refs.bib -o fixed.bib --venue-style short`<br>`citesieve serve` | 自动解析 Overleaf `.zip` 仅核查正文实际引用、5 级幻觉风险分诊、重复引用检测、一键安全补全 DOI/页码/顶会缩写，导出无损 `.bib` / `.patch` |
| **审稿人 / AC / 导师** | `citesieve check arxiv:2612.13684v1`<br>`citesieve check openreview:<id>`<br>`citesieve batch p1.zip arxiv:2612.13684v1 -o board.html`<br>`citesieve check paper.zip --check-claims` | 直接输入 arXiv/OpenReview 编号拉取源码或 PDF、多篇论文批量体检排行榜、可选基于公开摘要的正文论断一致性核查 |
| **AI Agent / CI 维护者** | GitHub Action（`action.yml`，`fail-on: high`）<br>Pre-commit 钩子（`citesieve-changed`）<br>`citesieve mcp` · `skills/check-citations/SKILL.md` | PR 自动引文门禁（输出到 `$GITHUB_STEP_SUMMARY`）、Git 增量提交拦截（`--changed-only`）、标准 stdio MCP 工具与 Agent Skill |

---

## 实测结果与局限

两轮独立抽样中，高风险占比都超过了预设的 2% 上限。6 条高风险均查到解析问题。修复后定向复查 23 条，未见高风险，仍有 5 条未知。定向复查不能代替新样本验收。[查看失败案例和复现方法](docs/stage4-validation.md)。

### 历史评测

所有评测严格执行**无 `OK` 预筛选**原则，完整方法与复现脚本见 [docs/benchmark-report.md](docs/benchmark-report.md)：

### 与上游 `bibtex-verifier` 离线横向对比（100 条高难度对抗集）

使用 `PYTHONPATH=src python scripts/compare_upstream.py` 一键复现（耗时 ~1 秒）：

| 评测维度 | CiteSieve (`v0.2.0`) | 上游 `bibtex-verifier` |
| --- | ---: | ---: |
| **100 条对抗幻觉总体检出率** | **100.0% (100/100)** | 69.0% (69/100) |
| **撤稿论文检出率（16 条）** | **100.0% (16/16)** | 0.0% (0/16) |
| **反义词 / 细微语义篡改（16 条）** | **100.0% (16/16)** | 6.2% (1/16) |
| **伪造 / 劫持标识符（16 条）** | **100.0% (16/16)** | 100.0% (16/16) |

### 跨学科真实论文与实战压力测试

- **当前固定回放**涵盖 100 条对抗用例和 50 条公开引用。对抗用例全部进入高或中风险，公开引用中 1 条高风险、16 条低风险、3 条未知。样本包含旧 PDF 切分错误，指标只反映该批用例的表现。详见[复核验收记录](docs/review-validation.md)。
- **历史联网测试 · 10 篇 5 学科真实 arXiv 论文采样**（CV / NLP / Robotics / Systems & Security / BioMed & Physics & Math，206 条）：**`FPR@high = 0.49%`**，**`FPR@(high+medium) = 0.97%`**。
- **77 条引文真实论文冷启动实测（`arXiv:2612.13684v1`，零 API Key，`--no-cache`）**：由 `v0.1.0` 的 `10m01s` 加速至 **`1m52s`（5.4× 提速）**，且 **`0 high / 0 medium / 0 NOT_FOUND`**。
- **实机 LLM 锚定论断核查（`DeepSeek-V4.1-Flash`）**：可选二阶段正文论断核查经实机验证 **100% 摘要原句锚定**；若模型输出未出现在拉取摘要中的伪造引文，引擎自动降级为 `UNVERIFIED`（`GROUNDING_FAILED`）。

---

## 本地 Web 工作台一览

| 桌面端风险分诊视图 | 移动端响应式视图 |
| :---: | :---: |
| ![CiteSieve 桌面端工作台](docs/assets/workbench-desktop.png) | ![CiteSieve 移动端工作台](docs/assets/workbench-mobile.png) |

### PDF 对照、批量核查和任务历史

- 展开标有「多来源一致」的记录，可以对照会议论文集、OpenReview 和经 OpenReview 收录的 DBLP 记录。只有题名、完整署名顺序、年份和主会都能严格核对的同分记录才会归在一起。[查看规则和验证结果](docs/conference-review.md)。
- 导入时点「只看待核对」筛选切分不确定的引用，对照原文修改。筛选不改变核查范围，开始按钮显示总数。
- 核查结束后点「逐条复核」，优先查看撤稿、标识符和作者冲突。可切换「优先复核」「待核实」「书目瑕疵」，各组只显示未确认条目。桌面可从左侧队列跳转，手机用上一条和下一条切换。点击「确认并继续」会保存复核进度，补查发现证据变化时会保留备注并重新提醒。
- 上传 PDF 后，在结果卡片点击页码查看参考文献原文。仅在该页唯一匹配时高亮。刷新标签页后可从历史任务查看摘录，完整 PDF 不写入任务快照。
- 「批量核查」按选择顺序逐篇执行。需要核对提取结果或选择主文件的项目会单独列出，可点击「单篇核对」。收起窗口不影响队列，关闭或刷新标签页会丢失待处理队列。
- 「历史任务」支持按文件名和状态筛选。最多保留 50 个任务，默认在新建任务或重启时清理超过 24 小时的旧记录。删除已结束的任务会移除其快照，保留原论文和已下载的报告。

### 三步工作流设计

1. **导入论文（`ZIP · BIB · BBL · PDF · arXiv · OpenReview`）**：在线导入栏支持输入 arXiv ID、OpenReview 链接或 PDF 网址一键拉取；本地上传推荐 Overleaf `.zip` 或 `.bib`/`.bbl`（多主 `.tex` 自动提供下拉选择）；点击 **「查看完整示例」** 可直接查看离线核查结果。
2. **核对提取**：进入步骤 2 自动收起导入区并展示来源类型徽章（`arXiv 源码 .bib/.bbl` / `OpenReview PDF` / `GROBID 解析`）；支持新增、删除、将 PDF 断行 **「↑ 合并」** 到上一行。
   - 预览每页最多 25 条。先看「优先核对」里的复杂格式，再用「卷页检索」对照原文和提取字段。可以逐条确认，也可以确认当前页标记项。修改字段会撤销这一条的确认。
   - 筛选和翻页只影响预览。开始核查时会提交所有保留条目。缺少题名时，Crossref 卷页候选供人工确认，系统不会自动填入候选题名或 DOI。参见[公开论文提取复查](docs/extraction-preview.md)。
3. **风险分诊、补全与论断核查**：首屏优先展示已撤稿和高风险条目，并按 **高优先级复核 → 重点复核 → 无法判断 → 书目瑕疵 → 未见异常** 排序。风险分级用于确定复核优先级，详情列出元数据差异与来源证据。
   - **单轴 5 张分诊卡 + 重复引用折叠提示**：发现重复 DOI / arXiv / 标题引用时在工具栏以紧凑徽章提示主条目；支持折叠无害预印本 `±1` 年差异。
   - **四列结构化字段对比表 & 中文文献支持**：支持中文/CJK 作者分隔符（`、`、`，`）与复姓识别、撤稿状态本地化展示；支持一键展开 **「核查正文论断」** 并排对照正文句与公开摘要原句。
   - **一键「补全 .bib」与修订收敛对比**：支持选择会刊风格（保持原样 / 顶会缩写 / 全称）预览并下载补全 `.bib` / `.patch`；重查后展开结果上方的对比栏，查看每条引用复核等级的变化。移除的条目单独标记。
   - **核查完成后导出**：任务运行、停止或失败时保留已有证据，暂停正式导出。完成后可选择「补查 N 条」补查来源请求失败的引用，或直接导出单文件自包含 HTML 报告、Markdown 报告、修订后 `.bib`、Unified `.patch` Diff、平面可读 CSV 清单及规范 JSON。

---

## 11 大外部学术与资源数据源

- **通用学术登记库**：Crossref、DataCite、OpenAlex（含撤稿标记 `is_retracted` / `update-to` 检测及摘要聚合）
- **预印本与计算机顶会**：arXiv（`id_list` 批量预拉取 + v1–v5 历史版本）、OpenReview（同时覆盖 v2 与 2023 年前 v1 会议论文）、DBLP、Semantic Scholar、ACL Anthology（按需本地 SQLite FTS5 索引）
- **生物医学与出版图书**：**Europe PMC / PubMed**（含生物医学撤稿标记与摘要）、**Open Library**（ISBN/书名图书核验）
- **开源软件与网页**：GitHub `CITATION.cff` / Releases 元数据（支持 `GITHUB_TOKEN`）、网页结构化元标签（`citation_*` / JSON-LD）、远端 PDF 首页元数据与可选 **GROBID** 服务

---

## 命令行、CI 与 Agent 集成

### 1. 统一命令行 (`citesieve`)

```bash
# 核查 Overleaf .zip、LaTeX 目录、.tex、.bib、.bbl、.pdf、arXiv/OpenReview 编号或 PDF 链接
citesieve check paper.zip --lang zh
citesieve check arxiv:2612.13684v1
citesieve check openreview:abc123 --grobid-url http://127.0.0.1:8070

# 可选二阶段正文论断与公开摘要一致性核查（零 LLM 或自定义 HTTP LLM）
citesieve check paper.zip --check-claims
citesieve check paper.zip --check-claims --llm-base-url https://api.openai.com/v1 --llm-model gpt-4o-mini

# 安全自动补全缺失的 DOI/页码/卷期/顶会缩写，并导出无损 .bib 与 .patch
citesieve enrich references.bib -o references.enriched.bib --patch-out enrich.patch --venue-style short

# 批量核查多篇论文并导出按风险排序的排行榜（HTML / MD / CSV / JSON）
citesieve batch paper1.zip paper2.zip arxiv:2612.13684v1 --format html -o batch.html

# 仅核查当前 git diff 中改动过的 BibTeX 引用条目
citesieve check references.bib --changed-only

# 检查 11 个数据源（及可选 GROBID）连通性与环境变量配置
citesieve doctor

# 按需构建/更新本地 ACL Anthology SQLite FTS5 索引
citesieve index update
```

### 2. Pre-commit 钩子

在 LaTeX 仓库的 `.pre-commit-config.yaml` 中添加以下配置，每次提交前自动核查改动过的 BibTeX 引用：

```yaml
repos:
  - repo: https://github.com/xujay11111/citesieve
    rev: 1e31db4713c6d08770de86afd9971aab506ddd39
    hooks:
      - id: citesieve-changed
```

### 3. GitHub Action（CI 论文引文门禁）

```yaml
name: Citation Audit
on: [pull_request]

jobs:
  citesieve:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0  # 启用 changed-only: true 对比 GITHUB_BASE_REF 时必须设置
      - uses: xujay11111/citesieve@1e31db4713c6d08770de86afd9971aab506ddd39
        with:
          path: main.tex
          lang: zh
          fail-on: high
          # changed-only: "true"  # 需配合上方 fetch-depth: 0
          openalex-api-key: ${{ secrets.OPENALEX_API_KEY }}
          semantic-scholar-api-key: ${{ secrets.SEMANTIC_SCHOLAR_API_KEY }}
```

### 4. MCP Server 与 Coding Agent Skill

CiteSieve 内置轻量级 stdio **MCP 服务**（`citesieve mcp`）以及适用于 Claude Code、Codex 与 Antigravity 的标准 **Agent Skill**（`skills/check-citations/SKILL.md`），对外提供 `audit_latex_project`、`verify_bib`、`check_citation` 与 `export_bib_patch` 四个工具。

---

## 隐私安全、部署与参与贡献

- **隐私与安全**：纯本地运行、零遥测，内置 `127.0.0.1` 绑定、`X-CiteSieve-Token`、严格 CSP、SSRF/308 重定向防护与流式 ZIP/tar 炸弹拦截。详见 [SECURITY.md](SECURITY.md) 与 [部署与密钥配置指南](docs/deployment.md)。
- **核查边界说明**：CiteSieve 核心核验的是参考文献元数据与外部权威数据库的一致性及撤稿状态；可选的「正文论断核查」仅基于公开摘要比对，不构成全文判决。风险分级仅用于排序人工复核优先级，不构成学术不端认定。
- **参与贡献**：欢迎提交 PR、新增数据源适配器或补充引文边界案例，详见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [docs/architecture.md](docs/architecture.md)。

---

## 许可协议与致谢

本项目基于 [MIT License](LICENSE) 开源。

CiteSieve 最初衍生自 [`Altman-conquer/bibtex-verifier`](https://github.com/Altman-conquer/bibtex-verifier)（MIT License，基于上游提交 `5b4961e` 与 `32df9cf`），随后独立完成了模块化分层重构、并发多源检索、幻觉风险分诊、格式无损 BibTeX 补丁、中英双语报告、本地工作台重设计与 MCP 集成。完整声明见 [NOTICE](NOTICE)。
