"use strict";

/* ==========================================================================
   CiteSieve Web Workbench — Pure Logic & Interactive Controller
   Zero external dependencies · Dual Browser / Node CommonJS export for tests
   ========================================================================== */

const RISK_SORT_ORDER = Object.freeze({
  high: 0,
  medium: 1,
  unknown: 2,
  low: 3,
  none: 4,
});

const VALID_RISKS = new Set(Object.keys(RISK_SORT_ORDER));

const SAMPLE_BIBTEX = `@article{lecun2015deep,
  title={Deep learning},
  author={LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal={Nature},
  year={2015},
  doi={10.1038/nature14539}
}

@article{fictional2025lunar,
  title={Fictional Lunar Cheese Factories in Multi-Agent Systems},
  author={LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal={Nature},
  year={2025},
  doi={10.1038/nature14539}
}

@inproceedings{he2016resnet_slip,
  title={Deep Residual Learning for Image Recognition},
  author={He, Kaiming and Zhang, Xiangyu and Ren, Shaoqing and Sun, Jian},
  booktitle={CVPR},
  year={2015}
}`;

const I18N = {
  zh: {
    "page.title": "引筛 · CiteSieve — 学术引用核查与幻觉分诊",
    "step.1": "导入论文",
    "step.2": "核对提取",
    "step.3": "风险分诊",
    "health.ready": "直连多源",
    "health.checking": "检测中…",
    "health.ok": "来源正常 ({ok}/{total})",
    "health.warn": "部分受限 ({ok}/{total})",
    "health.error": "来源异常",
    "nav.settings": "设置",
    "nav.guide": "说明",
    "hero.title": "学术参考文献核查与幻觉风险分诊",
    "hero.subtitle":
      "零配置本地直连多源核验（Crossref · OpenAlex · arXiv · OpenReview · DBLP · S2 · GitHub），生成带证据链的风险分诊与格式无损 BibTeX 补丁。",
    "hero.recommend": "推荐优先导入 Overleaf .zip 或 .bib",
    "recent.label": "最近核查",
    "input.tabFile": "上传文件",
    "input.tabPaste": "粘贴 BibTeX / 文本",
    "input.dropTitle": "拖拽论文压缩包或书目文件到此处，或点击选择",
    "input.dropHint":
      "优先推荐 Overleaf .zip（自动识别正文引用与 .bib/.bbl）或 .bib；也支持 .bbl、.tex、.pdf、.txt",
    "arxiv.title": "在线论文直查（arXiv / OpenReview / PDF 链接）",
    "arxiv.placeholder": "2612.13684 · openreview:abc123 · https://.../paper.pdf",
    "arxiv.fetch": "拉取并预览",
    "arxiv.fetching": "拉取中…",
    "arxiv.empty": "请输入 arXiv 编号、OpenReview 链接或 PDF 网址。",
    "sourceKind.arxiv_bib": "arXiv 源码 .bib",
    "sourceKind.arxiv_bbl": "arXiv 源码 .bbl",
    "sourceKind.arxiv_pdf": "arXiv PDF 回退",
    "sourceKind.openreview_pdf": "OpenReview PDF",
    "sourceKind.remote_pdf": "远程 PDF",
    "sourceKind.grobid": "GROBID 解析",
    "sourceKind.bbl": "LaTeX .bbl",
    "sourceKind.bib": "BibTeX .bib",
    "dup.summary": "发现 {count} 组重复引用",
    "dup.canonical": "建议保留主条目",
    "dup.basis.doi": "相同 DOI",
    "dup.basis.arxiv": "相同 arXiv",
    "dup.basis.title_author": "标题+作者高度重合",
    "enrich.toggle": "补全 .bib",
    "enrich.title": "一键补全 .bib 书目元数据",
    "enrich.subtitle":
      "仅为高置信度已核验条目补充缺失的 DOI、arXiv、页码、卷期与规范会刊名称，保留原有注释与排版。",
    "enrich.venueStyleLabel": "会刊名称风格",
    "enrich.stylePreserve": "保持原样",
    "enrich.styleShort": "统一顶会缩写 (NeurIPS / CVPR)",
    "enrich.styleFull": "统一完整官方全称",
    "enrich.generate": "生成补全预览",
    "enrich.generating": "生成中…",
    "enrich.diffPreview": "补全补丁预览",
    "enrich.summaryCount": "共生成 {count} 处安全补全",
    "enrich.noChanges": "当前已核验条目均无需补全（或缺少原始 .bib 源码）。",
    "enrich.downloadPatch": "下载 .patch",
    "enrich.downloadBib": "下载补全后 .bib",
    "claim.action": "核查正文论断",
    "claim.checking": "核查中…",
    "claim.manuscript": "正文句",
    "claim.abstract": "摘要原句",
    "claim.grounded": "已锚定摘要原句",
    "claim.ungrounded": "锚定校验未通过",
    "claim.deterministic": "确定性词面比对",
    "claim.llm": "AI 辅助比对",
    "claim.disclaimer": "提示：仅基于公开摘要，不构成全文判决；不改变原书目核验结论。",
    "claim.noResult": "未能找到该条目的正文引用上下文或公开摘要。",
    "claim.verdict.SUPPORTED": "摘要支持",
    "claim.verdict.PARTIALLY_SUPPORTED": "部分支持",
    "claim.verdict.NOT_IN_ABSTRACT": "摘要未提及",
    "claim.verdict.CONTRADICTED": "疑似与摘要冲突",
    "claim.verdict.UNVERIFIED": "无法确认",
    "claim.verdict.NO_CONTEXT": "无正文引用上下文",
    "claim.verdict.LEXICAL_MATCH": "关键词吻合",
    "claim.verdict.LOW_OVERLAP": "重合度偏低",
    "claim.verdict.NUMERIC_MISMATCH_HINT": "数值差异提示",
    "compare.summary": "较上一轮：高危 {h0}→{h1} · 中危 {m0}→{m1} · 已解决 {resolved} 条",
    "settings.grobidUrl": "GROBID 服务地址（可选，高精度 PDF 解析）",
    "input.pasteLabel": "直接粘贴 BibTeX 条目或参考文献纯文本",
    "input.formatLabel": "格式",
    "input.localNote": "所有核查在本机运行，不上传第三方中转服务器",
    "input.searchPlaceholder": "搜索标题、引用键、作者、DOI、arXiv 或年份...",
    "format.auto": "自动识别",
    "format.txt": "参考文献文本 (.txt)",
    "zip.multiMainTitle": "检测到多个 LaTeX 主文件候选",
    "zip.multiMainHint": "请选择论文主 .tex 文件以准确收集正文引用与 .bib 条目：",
    "zip.repreview": "按所选主文件重新提取",
    "zip.mainTex": "主文件",
    "action.clear": "清除",
    "action.extract": "提取并预览 →",
    "action.extracting": "提取中…",
    "action.sample": "试用示例",
    "action.backImport": "← 返回修改输入",
    "action.startAudit": "开始核查 →",
    "action.starting": "启动中…",
    "action.cancel": "停止核查",
    "action.openSettings": "打开设置",
    "action.retry": "重试",
    "action.resetFilters": "重置筛选条件",
    "action.cancelBtn": "取消",
    "action.save": "保存设置",
    "action.gotIt": "知道了",
    "action.copyBib": "复制 BibTeX",
    "action.copyDiff": "复制 Diff",
    "action.downloadPatchedBib": "下载修订 .bib",
    "action.expandEvidence": "展开字段对照与证据",
    "action.collapseEvidence": "收起字段对照",
    "action.investigate": "智能排查建议",
    "action.investigating": "排查中…",
    "preview.title": "核对提取条目",
    "preview.count": "{count} 条",
    "preview.addRow": "+ 新增条目",
    "preview.mergePrev": "↑ 合并",
    "preview.deleteRow": "删除",
    "preview.confirmExtraction": "我已对照原文核对 PDF/文本提取结果",
    "preview.emptyWarning": "请至少保留 1 条参考文献后再开始核查。",
    "col.key": "引用键",
    "col.title": "标题",
    "col.authors": "作者",
    "col.year": "年份",
    "col.identifiers": "DOI / arXiv / URL",
    "col.actions": "操作",
    "field.key": "引用键",
    "field.title": "标题",
    "field.authors": "作者",
    "field.author": "作者",
    "field.year": "年份",
    "field.venue": "期刊 / 会议",
    "field.doi": "DOI",
    "field.identifier": "DOI / 标识",
    "field.arxiv": "arXiv",
    "field.url": "URL",
    "field.software_version": "软件版本",
    "field.version": "版本",
    "field.editors": "编者",
    "field.editor": "编者",
    "field.journal": "期刊",
    "field.booktitle": "会议论文集",
    "field.pages": "页码",
    "field.volume": "卷",
    "field.number": "期",
    "field.publisher": "出版商",
    "field.ENTRYTYPE": "条目类型",
    "field.eprint": "预印本编号",
    "field.archiveprefix": "预印本平台",
    "field.retraction": "撤稿状态",
    "field.retracted": "撤稿状态",
    "retraction.false": "未撤稿",
    "retraction.true": "已撤稿",
    "field.empty": "未提供",
    "triage.disclaimer":
      "说明：仅核对外部书目数据库元数据，不判定正文论断支持关系；风险分级用于排序人工复核优先级，不构成学术不端认定。",
    "triage.empty": "当前筛选条件下暂无匹配条目。",
    "triage.ackProgress": "已人工确认 {checked} / {total}",
    "triage.retracted": "已撤稿",
    "triage.reviewed": "已人工确认",
    "triage.matchScore": "匹配度 {score}",
    "triage.rawTrace": "原始查询轨迹与证据 ID",
    "triage.evidenceId": "证据 ID",
    "triage.releases": "发布/出版日期记录",
    "triage.followUp": "二轮补查结论",
    "triage.noTitle": "未提供标题",
    "diff.field": "字段",
    "diff.submitted": "论文提交",
    "diff.source": "数据库来源",
    "diff.state": "状态",
    "risk.high": "疑似捏造",
    "risk.medium": "疑似拼接/篡改",
    "risk.low": "书目瑕疵",
    "risk.unknown": "无法判断",
    "risk.none": "未见异常",
    "risk.sub.high": "优先核查 · 标识符无效/多源未命中/撤稿",
    "risk.sub.medium": "作者或核心信息可疑错配",
    "risk.sub.low": "文献存在 · 字段细节有偏差",
    "risk.sub.unknown": "来源受限 / 非论文资源 / 提取粘连",
    "risk.sub.none": "已核对字段与权威来源一致",
    "status.ALL": "全部状态",
    "status.OK": "已匹配 (OK)",
    "status.WARNING": "待复查 (WARNING)",
    "status.ERROR": "信息冲突 (ERROR)",
    "status.NOT_FOUND": "未找到 (NOT_FOUND)",
    "status.UNVERIFIED": "未完成 (UNVERIFIED)",
    "status.short.OK": "已匹配",
    "status.short.WARNING": "待复查",
    "status.short.ERROR": "信息冲突",
    "status.short.NOT_FOUND": "未找到",
    "status.short.UNVERIFIED": "未完成",
    "job.queued": "排队中",
    "job.running": "核查中 ({checked}/{total})",
    "job.completed": "核查完成",
    "job.cancelled": "已停止",
    "job.failed": "核查出错",
    "check.matched": "一致",
    "check.needs_review": "需复核",
    "check.mismatch": "不一致",
    "check.not_provided": "未提供",
    "check.source_missing": "来源缺失",
    "check.unverified": "未核验",
    "toolbar.showAll": "显示全部风险 ×",
    "toolbar.collapsePreprint": "折叠无害预印本 ±1 年差异",
    "details.title": "运行详情与诊断",
    "details.coverage": "覆盖与缓存",
    "details.diagnostics": "输入诊断",
    "details.failures": "来源异常",
    "details.recentJobs": "切换最近任务",
    "details.none": "无",
    "details.checked": "已核查条目",
    "details.total": "书目总条目",
    "details.unverified": "未完成条目",
    "details.cacheHits": "缓存命中",
    "details.unused": "正文未引用",
    "export.html": "导出 HTML 报告",
    "export.md": "导出 Markdown",
    "export.more": "更多导出 ▾",
    "export.bib": "导出修订 .bib",
    "export.patch": "导出 .patch Diff",
    "export.csv": "导出 CSV 清单",
    "export.json": "导出 JSON",
    "rerun.menu": "重查 ▾",
    "rerun.continue": "补查未完成项",
    "rerun.revise": "按修订重查",
    "rerun.edit": "返回核对提取表",
    "revision.toggle": "修订与补丁",
    "revision.title": "修订草案与 BibTeX 局部补丁",
    "revision.subtitle":
      "基于已核验的外部证据生成只读补丁，保留原 .bib 注释、键名与缩进格式。",
    "revision.previewPatch": "预览 .bib 补丁",
    "revision.applyOnly": "应用并下载修订 .bib",
    "revision.applyRerun": "应用修订并重新核查 →",
    "revision.diffPreview": "Unified Diff 预览",
    "revision.empty": "当前报告没有可自动生成的修订草案；你可以直接返回步骤 2 手动编辑条目。",
    "revision.selectEdition": "选择引用版本 / 出版记录",
    "revision.keepOriginal": "保持原提交字段不变",
    "revision.noSelections": "请先勾选至少一项修订建议或选择目标版本。",
    "revision.noDiff": "所选修订未产生文本变更。",
    "investigate.deterministic": "确定性排查建议",
    "investigate.llm": "AI 辅助排查建议",
    "investigate.nextSteps": "建议排查步骤",
    "investigate.queries": "建议检索词",
    "link.doi": "DOI ↗",
    "link.source": "来源 ↗",
    "link.scholar": "Scholar ↗",
    "settings.title": "连接与核查设置",
    "settings.sourcesTitle": "1. 学术数据源与配额",
    "settings.sourcesHint":
      "核心核查完全由本地 Python 引擎直连各学术数据库完成，无需配置大模型即可使用。若服务端已设置环境变量，下方留空将自动复用服务端密钥。",
    "settings.crossrefEmail": "Crossref 联系邮箱 (Polite Pool)",
    "settings.enableCache": "启用本地查询缓存（加快重复核查并减少限流）",
    "settings.healthTitle": "环境变量与来源连通性",
    "settings.checkHealth": "一键检测来源连通性",
    "settings.healthIdle": "点击右侧按钮检测各数据源配置与网络可达性。",
    "settings.assistTitle": "2. 可选轻量 AI 辅助（非必填）",
    "settings.assistHint":
      "仅在需要增强非结构化 PDF/TXT 参考文献提取或深度排查建议时启用；核验判定与风险分级始终严格以数据库客观证据为准。",
    "settings.enableAssist": "启用可选 HTTP AI 辅助（PDF/TXT 落地提取 & 排查建议）",
    "settings.model": "模型名称 (Model)",
    "settings.apiKey": "API Key（仅存当前页面内存）",
    "settings.envConfigured": "服务端环境变量已就绪",
    "settings.envUnset": "未配置 Key（使用公共配额）",
    "guide.title": "CiteSieve 快速使用说明",
    "guide.s1Title": "1. 导入论文或书目",
    "guide.s1Body":
      "优先上传 Overleaf 导出的 .zip 或原始 .bib，可准确保留引用键并识别正文实际引用；也支持 .pdf 与纯文本，或点击“试用示例”直接体验。",
    "guide.s2Title": "2. 核对提取结果",
    "guide.s2Body":
      "对于 PDF/文本提取，可在预览表中增删条目或将断行“合并到上一行”；空必填项会以淡琥珀边框标出。",
    "guide.s3Title": "3. 按幻觉风险分诊与导出补丁",
    "guide.s3Body":
      "结果默认按“疑似捏造 → 疑似拼接 → 无法判断 → 书目瑕疵 → 未见异常”排序。勾选“已人工确认”追踪复核进度，最后导出单文件 HTML/Markdown 报告或格式无损的 .bib / .patch 补丁。",
    "footer.note": "零外部 CDN · 本地直连核验 · MIT License",
    "toast.settingsSaved": "设置已更新（密钥仅保留在当前页面内存）",
    "toast.copied": "已复制到剪贴板",
    "toast.sampleLoaded": "已载入 3 条示例文献，可直接核对并开始核查",
    "toast.cancelled": "已发送停止请求",
    "toast.followupStarted": "已启动未完成条目的二轮补查",
    "toast.exported": "导出完成",
    "err.noInput": "请先选择文件或粘贴参考文献文本，或点击“试用示例”。",
    "err.connect": "无法连接本地 CiteSieve 服务，请确认服务已启动后重试。",
    "err.noJob": "尚未生成核查任务，请先运行一次核查。",
  },
  en: {
    "page.title": "CiteSieve — Citation Audit & Hallucination Triage",
    "step.1": "Import",
    "step.2": "Review",
    "step.3": "Triage",
    "health.ready": "Direct Sources",
    "health.checking": "Checking…",
    "health.ok": "Sources OK ({ok}/{total})",
    "health.warn": "Partial ({ok}/{total})",
    "health.error": "Source Alert",
    "nav.settings": "Settings",
    "nav.guide": "Guide",
    "hero.title": "Academic Citation Audit & Hallucination Triage",
    "hero.subtitle":
      "Zero-config local multi-source verification (Crossref · OpenAlex · arXiv · OpenReview · DBLP · S2 · GitHub) with evidence-linked triage and format-preserving BibTeX patches.",
    "hero.recommend": "Overleaf .zip or .bib recommended first",
    "recent.label": "Recent Audits",
    "input.tabFile": "Upload File",
    "input.tabPaste": "Paste BibTeX / Text",
    "input.dropTitle": "Drop a LaTeX archive or bibliography file here, or click to browse",
    "input.dropHint":
      "Overleaf .zip (auto-detects cited keys & .bib/.bbl) or .bib recommended; .bbl, .tex, .pdf, and .txt also supported",
    "arxiv.title": "Fetch by arXiv / OpenReview / PDF URL",
    "arxiv.placeholder": "2612.13684 · openreview:abc123 · https://.../paper.pdf",
    "arxiv.fetch": "Fetch & Preview",
    "arxiv.fetching": "Fetching…",
    "arxiv.empty": "Enter an arXiv ID, OpenReview URL, or direct PDF URL.",
    "sourceKind.arxiv_bib": "arXiv Source .bib",
    "sourceKind.arxiv_bbl": "arXiv Source .bbl",
    "sourceKind.arxiv_pdf": "arXiv PDF Fallback",
    "sourceKind.openreview_pdf": "OpenReview PDF",
    "sourceKind.remote_pdf": "Remote PDF",
    "sourceKind.grobid": "GROBID Parsed",
    "sourceKind.bbl": "LaTeX .bbl",
    "sourceKind.bib": "BibTeX .bib",
    "dup.summary": "{count} duplicate group(s)",
    "dup.canonical": "Suggested canonical key",
    "dup.basis.doi": "Same DOI",
    "dup.basis.arxiv": "Same arXiv",
    "dup.basis.title_author": "Title + Author Match",
    "enrich.toggle": "Enrich .bib",
    "enrich.title": "One-Click .bib Auto-Enrich",
    "enrich.subtitle":
      "Safely backfills missing DOI, arXiv, pages, volume, and canonical venue names for verified entries while preserving comments and formatting.",
    "enrich.venueStyleLabel": "Venue Style",
    "enrich.stylePreserve": "Preserve Original",
    "enrich.styleShort": "Canonical Short (NeurIPS / CVPR)",
    "enrich.styleFull": "Canonical Full Name",
    "enrich.generate": "Preview Enrich Patch",
    "enrich.generating": "Generating…",
    "enrich.diffPreview": "Enrichment Patch Preview",
    "enrich.summaryCount": "{count} safe enrichment change(s)",
    "enrich.noChanges": "No enrichment changes needed (or no raw .bib source available).",
    "enrich.downloadPatch": "Download .patch",
    "enrich.downloadBib": "Download Enriched .bib",
    "claim.action": "Check Claim",
    "claim.checking": "Checking…",
    "claim.manuscript": "Manuscript Claim",
    "claim.abstract": "Abstract Evidence",
    "claim.grounded": "Quote Grounded",
    "claim.ungrounded": "Grounding Failed",
    "claim.deterministic": "Deterministic Lexical Check",
    "claim.llm": "AI-Assisted Check",
    "claim.disclaimer": "Note: Based on public abstract only — not a full-text verdict; does not alter metadata risk triage.",
    "claim.noResult": "No in-text citation context or public abstract available for this entry.",
    "claim.verdict.SUPPORTED": "Supported",
    "claim.verdict.PARTIALLY_SUPPORTED": "Partially Supported",
    "claim.verdict.NOT_IN_ABSTRACT": "Not in Abstract",
    "claim.verdict.CONTRADICTED": "Contradicted",
    "claim.verdict.UNVERIFIED": "Unverified",
    "claim.verdict.NO_CONTEXT": "No In-Text Context",
    "claim.verdict.LEXICAL_MATCH": "Lexical Match",
    "claim.verdict.LOW_OVERLAP": "Low Overlap",
    "claim.verdict.NUMERIC_MISMATCH_HINT": "Numeric Mismatch Hint",
    "compare.summary": "vs. previous: High {h0}→{h1} · Medium {m0}→{m1} · {resolved} resolved",
    "settings.grobidUrl": "GROBID Server URL (Optional, High-Accuracy PDF Parsing)",
    "input.pasteLabel": "Paste BibTeX entries or plain-text references",
    "input.formatLabel": "Format",
    "input.localNote": "Runs locally in Python — no third-party relay server required",
    "input.searchPlaceholder": "Search title, key, authors, DOI, arXiv, or year...",
    "format.auto": "Auto-detect",
    "format.txt": "Plain text references (.txt)",
    "zip.multiMainTitle": "Multiple candidate main .tex files detected",
    "zip.multiMainHint": "Pick your manuscript root .tex file to collect cited keys and .bib entries:",
    "zip.repreview": "Re-extract with Selected Main TeX",
    "zip.mainTex": "Main TeX",
    "action.clear": "Clear",
    "action.extract": "Extract & Preview →",
    "action.extracting": "Extracting…",
    "action.sample": "Try Sample",
    "action.backImport": "← Change Input",
    "action.startAudit": "Start Audit →",
    "action.starting": "Starting…",
    "action.cancel": "Stop Audit",
    "action.openSettings": "Open Settings",
    "action.retry": "Retry",
    "action.resetFilters": "Reset Filters",
    "action.cancelBtn": "Cancel",
    "action.save": "Save Settings",
    "action.gotIt": "Got it",
    "action.copyBib": "Copy BibTeX",
    "action.copyDiff": "Copy Diff",
    "action.downloadPatchedBib": "Download Patched .bib",
    "action.expandEvidence": "Field Diff & Evidence",
    "action.collapseEvidence": "Hide Evidence",
    "action.investigate": "Investigate",
    "action.investigating": "Investigating…",
    "preview.title": "Review Extracted Entries",
    "preview.count": "{count} entries",
    "preview.addRow": "+ Add Row",
    "preview.mergePrev": "↑ Merge",
    "preview.deleteRow": "Delete",
    "preview.confirmExtraction": "I have reviewed PDF/text extraction against the source document",
    "preview.emptyWarning": "Please keep at least 1 reference entry before starting an audit.",
    "col.key": "Cite Key",
    "col.title": "Title",
    "col.authors": "Authors",
    "col.year": "Year",
    "col.identifiers": "DOI / arXiv / URL",
    "col.actions": "Actions",
    "field.key": "Cite Key",
    "field.title": "Title",
    "field.authors": "Authors",
    "field.author": "Authors",
    "field.year": "Year",
    "field.venue": "Venue",
    "field.doi": "DOI",
    "field.identifier": "DOI / ID",
    "field.arxiv": "arXiv",
    "field.url": "URL",
    "field.software_version": "Version",
    "field.version": "Version",
    "field.editors": "Editors",
    "field.editor": "Editor",
    "field.journal": "Journal",
    "field.booktitle": "Booktitle",
    "field.pages": "Pages",
    "field.volume": "Volume",
    "field.number": "Number",
    "field.publisher": "Publisher",
    "field.ENTRYTYPE": "Entry Type",
    "field.eprint": "ePrint",
    "field.archiveprefix": "Archive Prefix",
    "field.retraction": "Retraction",
    "field.retracted": "Retraction",
    "retraction.false": "Not retracted",
    "retraction.true": "Retracted",
    "field.empty": "—",
    "triage.disclaimer":
      "Note: Metadata verification only; does not verify in-text claim support. Risk levels prioritize manual review and are not misconduct findings.",
    "triage.empty": "No references match the current filters.",
    "triage.ackProgress": "Reviewed {checked} / {total}",
    "triage.retracted": "RETRACTED",
    "triage.reviewed": "Reviewed",
    "triage.matchScore": "Match {score}",
    "triage.rawTrace": "Raw Query Trace & Evidence ID",
    "triage.evidenceId": "Evidence ID",
    "triage.releases": "Release / Publication Dates",
    "triage.followUp": "Follow-up Outcome",
    "triage.noTitle": "No title provided",
    "diff.field": "Field",
    "diff.submitted": "Submitted",
    "diff.source": "Source",
    "diff.state": "State",
    "risk.high": "Suspected Fabrication",
    "risk.medium": "Suspected Chimera",
    "risk.low": "Bib Defect",
    "risk.unknown": "Unknown",
    "risk.none": "Clean",
    "risk.sub.high": "Review first · Invalid ID / unfound / retracted",
    "risk.sub.medium": "Suspicious author or metadata mismatch",
    "risk.sub.low": "Work exists · Minor bibliographic drift",
    "risk.sub.unknown": "Source error / non-paper / PDF artifact",
    "risk.sub.none": "Checked fields match authoritative sources",
    "status.ALL": "All Statuses",
    "status.OK": "Matched (OK)",
    "status.WARNING": "Warning",
    "status.ERROR": "Error",
    "status.NOT_FOUND": "Not Found",
    "status.UNVERIFIED": "Unverified",
    "status.short.OK": "OK",
    "status.short.WARNING": "Warning",
    "status.short.ERROR": "Error",
    "status.short.NOT_FOUND": "Not Found",
    "status.short.UNVERIFIED": "Unverified",
    "job.queued": "Queued",
    "job.running": "Auditing ({checked}/{total})",
    "job.completed": "Completed",
    "job.cancelled": "Cancelled",
    "job.failed": "Failed",
    "check.matched": "Matched",
    "check.needs_review": "Needs Review",
    "check.mismatch": "Mismatch",
    "check.not_provided": "Not Provided",
    "check.source_missing": "Source Missing",
    "check.unverified": "Unverified",
    "toolbar.showAll": "Show All Risks ×",
    "toolbar.collapsePreprint": "Collapse ±1yr preprint drift",
    "details.title": "Run Details & Diagnostics",
    "details.coverage": "Coverage & Cache",
    "details.diagnostics": "Diagnostics",
    "details.failures": "Source Failures",
    "details.recentJobs": "Recent Audits",
    "details.none": "None",
    "details.checked": "Checked Entries",
    "details.total": "Total Entries",
    "details.unverified": "Unverified",
    "details.cacheHits": "Cache Hits",
    "details.unused": "Uncited Entries",
    "export.html": "Export HTML",
    "export.md": "Export Markdown",
    "export.more": "More Exports ▾",
    "export.bib": "Export Revised .bib",
    "export.patch": "Export .patch Diff",
    "export.csv": "Export CSV Plan",
    "export.json": "Export JSON",
    "rerun.menu": "Re-run ▾",
    "rerun.continue": "Follow-up Unverified",
    "rerun.revise": "Revise & Re-audit",
    "rerun.edit": "Edit Extracted Entries",
    "revision.toggle": "Revise & Patch",
    "revision.title": "Revision Drafts & Surgical BibTeX Patch",
    "revision.subtitle":
      "Generates evidence-backed patches while preserving original .bib comments, citation keys, and formatting.",
    "revision.previewPatch": "Preview .bib Patch",
    "revision.applyOnly": "Apply & Download .bib",
    "revision.applyRerun": "Apply & Re-audit →",
    "revision.diffPreview": "Unified Diff Preview",
    "revision.empty":
      "No automatic revision drafts available for this report. You can edit entries manually in Step 2.",
    "revision.selectEdition": "Select Citation Edition",
    "revision.keepOriginal": "Keep submitted fields",
    "revision.noSelections": "Select at least one field suggestion or edition first.",
    "revision.noDiff": "Selected revisions produced no textual diff.",
    "investigate.deterministic": "Deterministic Investigation",
    "investigate.llm": "AI-Assisted Investigation",
    "investigate.nextSteps": "Recommended Next Steps",
    "investigate.queries": "Suggested Search Queries",
    "link.doi": "DOI ↗",
    "link.source": "Source ↗",
    "link.scholar": "Scholar ↗",
    "settings.title": "Sources & Audit Settings",
    "settings.sourcesTitle": "1. Academic Sources & Quotas",
    "settings.sourcesHint":
      "Core verification runs locally in Python against scholarly registries with zero LLM needed. Leave keys blank to reuse server environment variables automatically.",
    "settings.crossrefEmail": "Crossref Contact Email (Polite Pool)",
    "settings.enableCache": "Enable local query cache (faster re-runs, fewer rate limits)",
    "settings.healthTitle": "Environment Variables & Source Reachability",
    "settings.checkHealth": "Check Sources Health",
    "settings.healthIdle": "Click to probe source reachability and server environment keys.",
    "settings.assistTitle": "2. Optional Lightweight AI Assist (Not Required)",
    "settings.assistHint":
      "Optional HTTP endpoint for grounded PDF/TXT extraction or deeper investigation hints. Audit verdicts always rely strictly on authoritative bibliographic records.",
    "settings.enableAssist": "Enable optional HTTP AI assist (grounded PDF/TXT & investigation)",
    "settings.model": "Model Name",
    "settings.apiKey": "API Key (kept in memory only)",
    "settings.envConfigured": "Server env var ready",
    "settings.envUnset": "No key set (public quota)",
    "guide.title": "CiteSieve Quick Guide",
    "guide.s1Title": "1. Import Paper or Bibliography",
    "guide.s1Body":
      "Upload an Overleaf .zip or raw .bib for exact keys and cited-only coverage, or import .pdf / plain text, or click Try Sample.",
    "guide.s2Title": "2. Review Extracted Entries",
    "guide.s2Body":
      "Add, delete, or merge broken PDF rows in the preview table. Missing required fields are highlighted in soft amber.",
    "guide.s3Title": "3. Triage by Hallucination Risk & Export Patches",
    "guide.s3Body":
      "Entries sort by Suspected Fabrication → Chimera → Unknown → Bib Defect → Clean. Track manual sign-off and export self-contained HTML/MD reports or format-preserving .bib / .patch files.",
    "footer.note": "Zero external CDN · Local Direct Audit · MIT License",
    "toast.settingsSaved": "Settings saved (keys stay in current page memory only)",
    "toast.copied": "Copied to clipboard",
    "toast.sampleLoaded": "Loaded 3 sample references — ready to review and audit",
    "toast.cancelled": "Cancellation requested",
    "toast.followupStarted": "Follow-up verification started for incomplete entries",
    "toast.exported": "Export downloaded",
    "err.noInput": "Select a file, paste references, or click Try Sample first.",
    "err.connect": "Unable to reach local CiteSieve server. Check that it is running and retry.",
    "err.noJob": "No active audit job yet. Run an audit first.",
  },
};

/* ==========================================================================
   Pure Logic Helpers (Exported for Unit Testing)
   ========================================================================== */

function getText(key, lang = "zh", vars = null) {
  const normalized = String(lang || "zh").toLowerCase().startsWith("en") ? "en" : "zh";
  const catalog = I18N[normalized] || I18N.zh;
  let template = catalog[key] ?? I18N.en[key] ?? I18N.zh[key] ?? key;
  if (vars && typeof vars === "object") {
    template = template.replace(/\{(\w+)\}/g, (_, name) =>
      vars[name] !== undefined && vars[name] !== null ? String(vars[name]) : `{${name}}`
    );
  }
  return template;
}

function fieldLabel(field, lang = "zh") {
  const clean = String(field || "").trim();
  if (!clean) return "";
  const lookupKey = `field.${clean}`;
  const translated = getText(lookupKey, lang);
  if (translated !== lookupKey) return translated;
  const lowerKey = `field.${clean.toLowerCase()}`;
  const lowerTranslated = getText(lowerKey, lang);
  return lowerTranslated !== lowerKey ? lowerTranslated : clean;
}

function normalizeSourceFailures(raw) {
  if (Array.isArray(raw)) return raw;
  if (raw && typeof raw === "object" && Array.isArray(raw.items)) return raw.items;
  return [];
}

function isRetractedReference(ref) {
  return Boolean(ref && (ref.retracted === true || ref.api_data?.retracted === true));
}

function normalizeRiskLevel(ref) {
  if (!ref || typeof ref !== "object") return "unknown";
  if (isRetractedReference(ref)) return "high";
  const raw = ref.hallucination_risk?.level;
  if (typeof raw === "string" && VALID_RISKS.has(raw)) return raw;
  if (ref.status === "OK") return "none";
  return "unknown";
}

function sortReferencesByRisk(references) {
  if (!Array.isArray(references)) return [];
  return [...references].sort((a, b) => {
    const retA = isRetractedReference(a) ? 0 : 1;
    const retB = isRetractedReference(b) ? 0 : 1;
    if (retA !== retB) return retA - retB;
    const rankA = RISK_SORT_ORDER[normalizeRiskLevel(a)] ?? 99;
    const rankB = RISK_SORT_ORDER[normalizeRiskLevel(b)] ?? 99;
    if (rankA !== rankB) return rankA - rankB;
    return String(a?.key || "").localeCompare(String(b?.key || ""));
  });
}

function formatSimilarity(value) {
  if (value === null || value === undefined || value === "") return "";
  const cleaned = typeof value === "string" ? value.replace(/%\s*$/, "").trim() : value;
  const num = Number(cleaned);
  if (!Number.isFinite(num)) return String(value);
  return `${num.toFixed(1)}%`;
}

function sanitizeDisplayText(text, { repairHyphen = false } = {}) {
  if (text === null || text === undefined) return "";
  let out = String(text);
  // Round long raw Python float percentages like 31.11111111111111% -> 31.1%
  out = out.replace(/(\d+\.\d{2,})%/g, (_, digits) => {
    const parsed = Number(digits);
    return Number.isFinite(parsed) ? `${parsed.toFixed(1)}%` : `${digits}%`;
  });
  if (repairHyphen) {
    out = out.replace(/([a-z])- ([a-z])/g, "$1$2");
  }
  return out;
}

function formatFieldValue(value, lang = "zh") {
  const empty = getText("field.empty", lang);
  if (value === null || value === undefined) return empty;
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed ? sanitizeDisplayText(trimmed) : empty;
  }
  if (Array.isArray(value)) {
    const items = value
      .map((item) => formatFieldValue(item, lang))
      .filter((item) => item && item !== empty);
    if (!items.length) return empty;
    return items.join(lang === "en" ? ", " : "、");
  }
  if (typeof value === "object") {
    const pairs = Object.entries(value)
      .map(([k, v]) => {
        const formatted = formatFieldValue(v, lang);
        return formatted !== empty ? `${k}: ${formatted}` : "";
      })
      .filter(Boolean);
    return pairs.length ? pairs.join(lang === "en" ? "; " : "；") : empty;
  }
  return String(value);
}

function extractSearchHaystack(ref) {
  if (!ref || typeof ref !== "object") return "";
  const orig = ref.original_fields || {};
  const api = ref.api_data || {};
  const checks = ref.checks || {};
  const authors = [
    ref.bib_authors,
    orig.author,
    Array.isArray(api.authors) ? api.authors.join(" ") : api.authors,
  ];
  const arxivParts = [
    orig.eprint,
    orig.arxiv,
    orig.arxiv_id,
    api.arxiv_id,
    checks.arxiv?.input_value,
    checks.arxiv?.source_value,
  ];
  const doiParts = [
    ref.bib_doi,
    orig.doi,
    api.doi,
    api.linked_registry_doi,
    checks.doi?.input_value,
    checks.doi?.source_value,
    checks.identifier?.input_value,
    checks.identifier?.source_value,
  ];
  const yearParts = [
    ref.bib_year,
    orig.year,
    api.year,
    checks.year?.input_value,
    checks.year?.source_value,
  ];
  const titleParts = [ref.bib_title, orig.title, api.title];
  return [ref.key, ...titleParts, ...authors, ...doiParts, ...arxivParts, ...yearParts]
    .filter((part) => part !== null && part !== undefined && String(part).trim() !== "")
    .map((part) => String(part).toLowerCase())
    .join(" ");
}

function matchesSearch(ref, query) {
  const trimmed = String(query || "").trim().toLowerCase();
  if (!trimmed) return true;
  const tokens = trimmed.split(/\s+/).filter(Boolean);
  const haystack = extractSearchHaystack(ref);
  return tokens.every((token) => haystack.includes(token));
}

function isBenignPreprintYearDrift(ref) {
  if (!ref || typeof ref !== "object") return false;
  if (ref.retracted === true || ref.api_data?.retracted === true) return false;
  const level = normalizeRiskLevel(ref);
  if (level === "high" || level === "medium" || level === "unknown") return false;

  const checks = ref.checks || {};
  const details = Array.isArray(ref.issue_details) ? ref.issue_details : [];

  const explicitFlag =
    checks.year?.benign_preprint_year_drift === true ||
    details.some((item) => item && item.benign_preprint_year_drift === true);
  if (explicitFlag) {
    const hasSevereIssue = details.some(
      (item) =>
        item &&
        item.code &&
        !["YEAR_DIFFERENCE", "PREPRINT", "VENUE_DIFFERENCE"].includes(item.code) &&
        item.severity === "error"
    );
    return !hasSevereIssue;
  }

  if (level !== "low" || ref.status !== "WARNING") return false;
  const titleState = checks.title?.state;
  const authorState = checks.authors?.state;
  if (titleState && !["matched", "needs_review"].includes(titleState)) return false;
  if (authorState === "mismatch") return false;

  const yearGiven = parseInt(String(checks.year?.input_value ?? ref.bib_year ?? "").slice(0, 4), 10);
  const yearSource = parseInt(
    String(checks.year?.source_value ?? ref.api_data?.year ?? "").slice(0, 4),
    10
  );
  if (!Number.isFinite(yearGiven) || !Number.isFinite(yearSource)) return false;
  if (Math.abs(yearGiven - yearSource) !== 1) return false;

  const nonBenignIssues = details.filter(
    (item) => item && item.code && !["YEAR_DIFFERENCE", "PREPRINT"].includes(item.code)
  );
  if (nonBenignIssues.length > 0) return false;

  const orig = ref.original_fields || {};
  const api = ref.api_data || {};
  const preprintSignals = [
    orig.eprint,
    orig.archiveprefix,
    orig.journal,
    orig.booktitle,
    orig.url,
    orig.doi,
    api.arxiv_id,
    api.source,
    api.venue,
    api.url,
    api.doi,
    ref.source,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();

  return /arxiv|preprint|biorxiv|medrxiv|10\.48550/.test(preprintSignals);
}

function filterReferences(
  references,
  { riskFilter = "all", statusFilter = "ALL", search = "", collapsePreprintDrift = false } = {}
) {
  const sorted = sortReferencesByRisk(references);
  return sorted.filter((ref) => {
    if (riskFilter && riskFilter !== "all" && normalizeRiskLevel(ref) !== riskFilter) {
      return false;
    }
    if (statusFilter && statusFilter !== "ALL" && ref.status !== statusFilter) {
      return false;
    }
    if (collapsePreprintDrift && isBenignPreprintYearDrift(ref)) {
      return false;
    }
    if (search && !matchesSearch(ref, search)) {
      return false;
    }
    return true;
  });
}

function formatCheckValue(field, value, lang = "zh") {
  const normField = String(field || "").trim().toLowerCase();
  if (normField === "retraction" || normField === "retracted") {
    if (value === false || (typeof value === "string" && value.trim().toLowerCase() === "false")) {
      return getText("retraction.false", lang);
    }
    if (value === true || (typeof value === "string" && value.trim().toLowerCase() === "true")) {
      return getText("retraction.true", lang);
    }
  }
  return formatFieldValue(value, lang);
}

function buildFieldDiffRows(ref, lang = "zh") {
  const checks = ref?.checks || {};
  const orig = ref?.original_fields || {};
  const api = ref?.api_data || {};

  const coreSpecs = [
    {
      field: "title",
      checkKeys: ["title"],
      fallbackInput: ref?.bib_title || orig.title,
      fallbackSource: api.title,
      alwaysShow: true,
    },
    {
      field: "authors",
      checkKeys: ["authors", "author"],
      fallbackInput: ref?.bib_authors || orig.author,
      fallbackSource: api.authors,
      alwaysShow: true,
    },
    {
      field: "year",
      checkKeys: ["year"],
      fallbackInput: ref?.bib_year || orig.year,
      fallbackSource: api.year,
      alwaysShow: true,
    },
    {
      field: "venue",
      checkKeys: ["venue"],
      fallbackInput: orig.journal || orig.booktitle || orig.publisher || "",
      fallbackSource: api.venue || api.publisher || "",
      alwaysShow: true,
    },
    {
      field: "doi",
      checkKeys: ["doi", "identifier"],
      fallbackInput: ref?.bib_doi || orig.doi,
      fallbackSource: api.doi || api.linked_registry_doi,
      alwaysShow: true,
    },
    {
      field: "arxiv",
      checkKeys: ["arxiv"],
      fallbackInput: orig.eprint || orig.arxiv || "",
      fallbackSource: api.arxiv_id || "",
      alwaysShow: false,
    },
    {
      field: "url",
      checkKeys: ["url"],
      fallbackInput: orig.url || "",
      fallbackSource: api.url || "",
      alwaysShow: false,
    },
    {
      field: "software_version",
      checkKeys: ["software_version"],
      fallbackInput: orig.version || "",
      fallbackSource: api.software_version || "",
      alwaysShow: false,
    },
  ];

  const seenCheckKeys = new Set();
  const rows = [];
  const emptyMarker = getText("field.empty", lang);

  for (const spec of coreSpecs) {
    let matchedCheck = null;
    for (const ck of spec.checkKeys) {
      if (checks[ck] && typeof checks[ck] === "object") {
        matchedCheck = checks[ck];
        seenCheckKeys.add(ck);
        break;
      }
    }
    const rawInput =
      matchedCheck && matchedCheck.input_value !== undefined && matchedCheck.input_value !== null && matchedCheck.input_value !== ""
        ? matchedCheck.input_value
        : spec.fallbackInput;
    const rawSource =
      matchedCheck && matchedCheck.source_value !== undefined && matchedCheck.source_value !== null && matchedCheck.source_value !== ""
        ? matchedCheck.source_value
        : spec.fallbackSource;

    const inputValue = formatFieldValue(rawInput, lang);
    const sourceValue = formatFieldValue(rawSource, lang);

    if (!spec.alwaysShow && !matchedCheck && inputValue === emptyMarker && sourceValue === emptyMarker) {
      continue;
    }

    const state =
      matchedCheck?.state ||
      (inputValue === emptyMarker && sourceValue === emptyMarker
        ? "not_provided"
        : sourceValue === emptyMarker
          ? "source_missing"
          : inputValue === emptyMarker
            ? "not_provided"
            : "unverified");

    rows.push({
      field: spec.field,
      label: getText(`field.${spec.field}`, lang),
      inputValue,
      sourceValue,
      state,
      stateLabel: getText(`check.${state}`, lang),
    });
  }

  for (const [key, check] of Object.entries(checks)) {
    if (seenCheckKeys.has(key) || !check || typeof check !== "object") continue;
    const state = check.state || "unverified";
    rows.push({
      field: key,
      label: fieldLabel(key, lang),
      inputValue: formatCheckValue(key, check.input_value, lang),
      sourceValue: formatCheckValue(key, check.source_value, lang),
      state,
      stateLabel: getText(`check.${state}`, lang),
    });
  }

  return rows;
}

function deduplicateReleases(ref) {
  const seen = new Set();
  const items = [];

  const addRecord = (tag, date, url = "") => {
    const cleanTag = String(tag || "").trim();
    const cleanDate = String(date || "").trim();
    if (!cleanTag && !cleanDate) return;
    const dedupeKey = `${cleanTag.toLowerCase()}|${cleanDate.toLowerCase()}`;
    if (seen.has(dedupeKey)) return;
    seen.add(dedupeKey);
    items.push({ tag: cleanTag, date: cleanDate, url: safeHttpUrl(url) });
  };

  const inspectRecord = (record) => {
    if (!record || typeof record !== "object") return;
    if (record.publication_dates && typeof record.publication_dates === "object") {
      for (const [k, v] of Object.entries(record.publication_dates)) {
        if (v !== null && v !== undefined && String(v).trim()) {
          addRecord(k, String(v));
        }
      }
    }
    if (Array.isArray(record.releases)) {
      for (const rel of record.releases) {
        if (typeof rel === "string") {
          addRecord(rel, "");
        } else if (rel && typeof rel === "object") {
          addRecord(rel.tag || rel.version || rel.name, rel.date || rel.published_at || "", rel.url || "");
        }
      }
    }
    if (Array.isArray(record.recent_releases)) {
      for (const rel of record.recent_releases) {
        if (typeof rel === "string") {
          addRecord(rel, "");
        } else if (rel && typeof rel === "object") {
          addRecord(rel.tag || rel.version || rel.name, rel.date || rel.published_at || "", rel.url || "");
        }
      }
    }
  };

  inspectRecord(ref?.api_data);
  const followUpEvidence = ref?.follow_up?.evidence;
  if (Array.isArray(followUpEvidence)) {
    for (const ev of followUpEvidence) {
      inspectRecord(ev?.record);
      inspectRecord(ev);
    }
  }
  return items;
}

function buildRequestHeaders(token, { json = false } = {}) {
  const headers = { Accept: "application/json" };
  if (token) {
    headers["X-CiteSieve-Token"] = String(token);
  }
  if (json) {
    headers["Content-Type"] = "application/json; charset=utf-8";
  }
  return headers;
}

function safeHttpUrl(raw) {
  if (!raw || typeof raw !== "string") return "";
  const trimmed = raw.trim();
  if (!trimmed) return "";
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    return "";
  }
  return "";
}

function buildScholarUrl(ref) {
  const title = String(ref?.bib_title || ref?.original_fields?.title || ref?.api_data?.title || "").trim();
  const authorsRaw = String(ref?.bib_authors || ref?.original_fields?.author || "").trim();
  const firstAuthor = authorsRaw
    .split(/\s+and\s+|,|;/i)
    .map((s) => s.trim())
    .find(Boolean);
  const query = [title, firstAuthor].filter(Boolean).join(" ") || String(ref?.key || "");
  return `https://scholar.google.com/scholar?q=${encodeURIComponent(query)}`;
}

function computeStepStates({ currentStep = 1, hasPreview = false, hasJob = false, jobCompleted = false } = {}) {
  const step = Number(currentStep) || 1;
  return {
    1: {
      active: step === 1,
      completed: step > 1 && hasPreview,
      disabled: false,
    },
    2: {
      active: step === 2,
      completed: step > 2 && hasJob,
      disabled: !hasPreview,
    },
    3: {
      active: step === 3,
      completed: step === 3 && jobCompleted,
      disabled: !hasJob,
    },
  };
}

function mergePreviewRows(entries, index) {
  if (!Array.isArray(entries) || index <= 0 || index >= entries.length) {
    return Array.isArray(entries) ? entries.map((e) => ({ ...e })) : [];
  }
  const next = entries.map((e) => ({ ...e }));
  const prev = next[index - 1];
  const curr = next[index];

  const concatField = (a, b, sep = " ") => {
    const sa = String(a || "").trim();
    const sb = String(b || "").trim();
    if (!sa) return sb;
    if (!sb) return sa;
    return `${sa}${sep}${sb}`;
  };

  prev.title = concatField(prev.title, curr.title, " ");
  prev.author = concatField(prev.author, curr.author, " and ");
  if (!String(prev.year || "").trim() && String(curr.year || "").trim()) prev.year = curr.year;
  if (!String(prev.doi || "").trim() && String(curr.doi || "").trim()) prev.doi = curr.doi;
  if (!String(prev.eprint || "").trim() && String(curr.eprint || "").trim()) prev.eprint = curr.eprint;
  if (!String(prev.url || "").trim() && String(curr.url || "").trim()) prev.url = curr.url;

  next.splice(index, 1);
  return next;
}

function formatBibtexEntry(ref) {
  const orig = ref?.original_fields || {};
  const entryType = String(orig.ENTRYTYPE || ref?.api_data?.entry_type || "article").replace(/^@/, "");
  const key = String(ref?.key || orig.ID || "citation");
  const fields = {
    title: orig.title || ref?.bib_title || "",
    author: orig.author || ref?.bib_authors || "",
    year: orig.year || ref?.bib_year || "",
    journal: orig.journal || "",
    booktitle: orig.booktitle || "",
    doi: orig.doi || ref?.bib_doi || "",
    eprint: orig.eprint || "",
    url: orig.url || "",
  };
  const lines = [`@${entryType}{${key},`];
  for (const [k, v] of Object.entries(fields)) {
    const val = String(v || "").trim();
    if (val) {
      lines.push(`  ${k} = {${val}},`);
    }
  }
  lines.push("}");
  return lines.join("\n");
}

function isReferenceAcknowledged(ref, acknowledgements = {}) {
  if (!ref || typeof ref !== "object") return false;
  const ackMap = acknowledgements && typeof acknowledgements === "object" ? acknowledgements : {};
  const entry = ackMap[ref.key];
  if (entry !== undefined && entry !== null) {
    if (typeof entry === "object") return Boolean(entry.acknowledged);
    return Boolean(entry);
  }
  return Boolean(ref.acknowledged);
}

const SOURCE_DISPLAY_NAMES = Object.freeze({
  crossref: "Crossref",
  datacite: "DataCite",
  openalex: "OpenAlex",
  arxiv: "arXiv",
  openreview: "OpenReview",
  dblp: "DBLP",
  semantic_scholar: "Semantic Scholar",
  github: "GitHub",
  europe_pmc: "Europe PMC (BioMed)",
  openlibrary: "Open Library (Books)",
  acl_anthology: "ACL Anthology FTS5",
  grobid: "GROBID PDF",
});

function normalizeHealthItems(healthData, lang = "zh") {
  if (!healthData || typeof healthData !== "object") return [];
  const items = [];
  const labelFor = (raw) => SOURCE_DISPLAY_NAMES[String(raw || "").toLowerCase()] || String(raw || "source");
  if (Array.isArray(healthData.sources)) {
    for (const s of healthData.sources) {
      items.push({
        name: labelFor(s.name || s.source || "source"),
        ok: Boolean(s.ok ?? s.reachable ?? s.ready),
        detail: s.detail || s.message || s.error || s.status || "",
      });
    }
  } else if (healthData.sources && typeof healthData.sources === "object") {
    for (const [name, info] of Object.entries(healthData.sources)) {
      if (typeof info === "object" && info !== null) {
        const latency = info.latency_ms ?? info.elapsed_ms;
        const ok = Boolean(
          info.ok ?? info.reachable ?? info.ready ?? (info.status === "ok" || info.status === "ready")
        );
        const detailParts = [];
        if (info.status && info.status !== "ok") detailParts.push(info.status);
        else if (ok) detailParts.push("OK");
        if (latency !== null && latency !== undefined) detailParts.push(`${latency}ms`);
        if (info.error) detailParts.push(info.error);
        if (info.pause_reason) detailParts.push(info.pause_reason);
        items.push({
          name: labelFor(name),
          ok,
          detail: detailParts.join(" · ") || (ok ? "OK" : "Unavailable"),
        });
      } else {
        items.push({ name: labelFor(name), ok: Boolean(info), detail: String(info) });
      }
    }
  }

  const env = healthData.env_configured || {};
  const envFlags = [
    ["OpenAlex Key", healthData.openalex_key_configured ?? env.openalex_api_key ?? env.openalex],
    [
      "Semantic Scholar Key",
      healthData.semantic_scholar_key_configured ?? env.semantic_scholar_api_key ?? env.semantic_scholar,
    ],
    ["GitHub Token", healthData.github_token_configured ?? env.github_token ?? env.github],
    ["ACL Anthology FTS5", healthData.acl_index_ready ?? env.acl_index],
  ];
  for (const [label, configured] of envFlags) {
    if (configured !== undefined) {
      items.push({
        name: label,
        ok: Boolean(configured),
        isConfig: true,
        detail: configured ? getText("settings.envConfigured", lang) : getText("settings.envUnset", lang),
      });
    }
  }
  return items;
}

function parseQuickFetchSpec(raw) {
  const clean = String(raw || "").trim();
  if (!clean) return null;
  if (
    /^openreview:[A-Za-z0-9_-]+$/i.test(clean) ||
    /^https?:\/\/(?:www\.)?openreview\.net\/(?:forum|pdf)\?[^#]*\bid=[A-Za-z0-9_-]+/i.test(clean)
  ) {
    return { kind: "openreview", field: "openreview_id", value: clean };
  }
  if (
    /^(?:arxiv:)?(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?$/i.test(clean) ||
    /^https?:\/\/(?:www\.|export\.)?arxiv\.org\/(?:abs|pdf|src|e-print)\//i.test(clean)
  ) {
    return { kind: "arxiv", field: "arxiv_id", value: clean };
  }
  if (/^https?:\/\//i.test(clean)) {
    return { kind: "pdf_url", field: "pdf_url", value: clean };
  }
  return { kind: "arxiv", field: "arxiv_id", value: clean };
}

function sourceKindInfo(sourceKind, lang = "zh") {
  const clean = String(sourceKind || "").trim().toLowerCase();
  if (!clean) return null;
  const known = {
    arxiv_bib: "source",
    arxiv_bbl: "source",
    arxiv_pdf: "fallback",
    openreview_pdf: "fallback",
    remote_pdf: "fallback",
    grobid: "source",
    bbl: "source",
    bib: "source",
  };
  if (!known[clean]) return null;
  return {
    kind: clean,
    label: getText(`sourceKind.${clean}`, lang),
    tone: known[clean],
  };
}

function formatDuplicateGroups(duplicates, lang = "zh") {
  if (!Array.isArray(duplicates)) return [];
  return duplicates
    .filter((g) => g && typeof g === "object" && Array.isArray(g.keys) && g.keys.length >= 2)
    .map((g, idx) => {
      const basis = String(g.match_basis || "title_author");
      const basisKey = `dup.basis.${basis}`;
      const translatedBasis = getText(basisKey, lang);
      return {
        groupId: String(g.group_id || `dup-${idx + 1}`),
        keys: g.keys.map((k) => String(k)),
        canonicalKey: String(g.canonical_key || g.keys[0]),
        basis,
        basisLabel: translatedBasis !== basisKey ? translatedBasis : basis,
        title: sanitizeDisplayText(g.title || ""),
        reason: sanitizeDisplayText(g.reason || ""),
      };
    });
}

function normalizeClaimItems(payload, key = "", lang = "zh") {
  if (!payload || typeof payload !== "object") return [];
  let rawItems = [];
  if (Array.isArray(payload)) {
    rawItems = payload;
  } else if (Array.isArray(payload.items)) {
    rawItems = payload.items;
  } else if (Array.isArray(payload.claims)) {
    rawItems = payload.claims;
  } else if (Array.isArray(payload.results)) {
    rawItems = payload.results;
  } else if (payload.results && typeof payload.results === "object") {
    if (key && Array.isArray(payload.results[key])) {
      rawItems = payload.results[key];
    } else if (key && payload.results[key] && typeof payload.results[key] === "object") {
      rawItems = [payload.results[key]];
    } else {
      for (const [k, v] of Object.entries(payload.results)) {
        if (Array.isArray(v)) rawItems.push(...v.map((item) => ({ key: k, ...item })));
        else if (v && typeof v === "object") rawItems.push({ key: k, ...v });
      }
    }
  } else if (payload.verdict || payload.claim_quote || payload.sentence) {
    rawItems = [payload];
  }

  const toneForVerdict = (verdict) => {
    const v = String(verdict || "UNVERIFIED").toUpperCase();
    if (v === "SUPPORTED" || v === "LEXICAL_MATCH") return "supported";
    if (v === "PARTIALLY_SUPPORTED" || v === "LOW_OVERLAP") return "partial";
    if (v === "CONTRADICTED" || v === "NUMERIC_MISMATCH_HINT") return "contradicted";
    return "neutral";
  };

  return rawItems
    .filter((item) => item && typeof item === "object" && (!key || !item.key || item.key === key))
    .map((item) => {
      const verdict = String(item.verdict || "UNVERIFIED").toUpperCase();
      const verdictKey = `claim.verdict.${verdict}`;
      const translatedVerdict = getText(verdictKey, lang);
      const groundingFailed = Boolean(
        item.grounding_failed ||
          item.grounded === false ||
          (Array.isArray(item.flags) && item.flags.includes("GROUNDING_FAILED"))
      );
      const grounded =
        !groundingFailed &&
        (item.grounding_verified !== undefined
          ? Boolean(item.grounding_verified)
          : item.grounded !== undefined
            ? Boolean(item.grounded)
            : Boolean(item.abstract_quote));
      const mode = String(item.mode || payload.mode || "deterministic").toLowerCase();
      return {
        key: String(item.key || key || ""),
        verdict,
        verdictTone: toneForVerdict(verdict),
        verdictLabel: translatedVerdict !== verdictKey ? translatedVerdict : verdict,
        mode: mode === "llm" ? "llm" : "deterministic",
        claimQuote: sanitizeDisplayText(item.claim_quote || item.sentence || item.context || ""),
        abstractQuote: sanitizeDisplayText(item.abstract_quote || item.abstract_excerpt || item.abstract || ""),
        rationale: sanitizeDisplayText(item.rationale || item.explanation || ""),
        file: String(item.file || ""),
        line: item.line ? Number(item.line) : 0,
        section: String(item.section || ""),
        groundingFailed,
        grounded,
        abstractSource: String(item.abstract_source || item.source || ""),
        disclaimer: sanitizeDisplayText(item.disclaimer || getText("claim.disclaimer", lang)),
      };
    });
}

function formatConvergenceSummary(compareData, lang = "zh") {
  if (!compareData || typeof compareData !== "object") return "";
  const before = compareData.before_risk_counts || compareData.parent_risk_counts || compareData.before?.risk_counts || compareData.before || {};
  const after = compareData.after_risk_counts || compareData.child_risk_counts || compareData.after?.risk_counts || compareData.after || {};
  const h0 = before.high ?? compareData.risk_delta?.high?.before;
  const h1 = after.high ?? compareData.risk_delta?.high?.after;
  const m0 = before.medium ?? compareData.risk_delta?.medium?.before;
  const m1 = after.medium ?? compareData.risk_delta?.medium?.after;
  if (h0 === undefined && h1 === undefined && m0 === undefined && m1 === undefined) return "";
  const resolved = Array.isArray(compareData.resolved_keys)
    ? compareData.resolved_keys.length
    : Number(compareData.resolved_count ?? 0);
  return getText("compare.summary", lang, {
    h0: h0 ?? 0,
    h1: h1 ?? 0,
    m0: m0 ?? 0,
    m1: m1 ?? 0,
    resolved,
  });
}

function buildJobPayload({
  filename = "references.bib",
  entries = [],
  diagnostics = [],
  rawBib = null,
  citationContexts = null,
  sourceKind = "",
  settings = {},
} = {}) {
  const payload = {
    filename: filename || "references.bib",
    entries: Array.isArray(entries) ? entries : [],
    diagnostics: Array.isArray(diagnostics) ? diagnostics : [],
    raw_bib: rawBib ?? null,
    settings: settings || {},
  };
  if (citationContexts && typeof citationContexts === "object" && Object.keys(citationContexts).length > 0) {
    payload.citation_contexts = citationContexts;
  }
  if (sourceKind && String(sourceKind).trim()) {
    payload.source_kind = String(sourceKind).trim();
  }
  return payload;
}

function getTexLocation(ref) {
  if (!ref || typeof ref !== "object") return "";
  if (typeof ref.tex_location === "string" && ref.tex_location.trim()) return ref.tex_location.trim();
  const formatLoc = (loc) => {
    if (!loc) return "";
    if (typeof loc === "string") return loc.trim();
    if (typeof loc === "object" && loc.file) {
      const base = String(loc.file).split("/").pop();
      return loc.line ? `${base}:${loc.line}` : base;
    }
    return "";
  };
  for (const list of [ref.manuscript_locations, ref.locations, ref.original_fields?._citation_locations]) {
    if (Array.isArray(list) && list.length) {
      const formatted = formatLoc(list[0]);
      if (formatted) return formatted;
    }
  }
  const orig = ref.original_fields || {};
  if (typeof orig._tex_location === "string" && orig._tex_location.trim()) return orig._tex_location.trim();
  if (orig._source_file) {
    const base = String(orig._source_file).split("/").pop();
    return orig._line_start ? `${base}:${orig._line_start}` : base;
  }
  return "";
}

function parseContentDispositionFilename(disp, fallback) {
  const header = String(disp || "");
  const extMatch = header.match(/filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i);
  if (extMatch && extMatch[1]) {
    try {
      const decoded = decodeURIComponent(extMatch[1].trim().replace(/^"|"$/g, ""));
      const cleaned = decoded.replace(/[/\\]/g, "_").trim();
      if (cleaned) return cleaned;
    } catch {
      /* fall through to plain filename */
    }
  }
  const plainMatch = header.match(/filename\s*=\s*"([^"]+)"/i) || header.match(/filename\s*=\s*([^;]+)/i);
  if (plainMatch && plainMatch[1]) {
    const cleaned = plainMatch[1].trim().replace(/^"|"$/g, "").replace(/[/\\]/g, "_").trim();
    if (cleaned) return cleaned;
  }
  return fallback;
}

/* ==========================================================================
   Browser Controller
   ========================================================================== */

function initWorkbench() {
  const $ = (id) => document.getElementById(id);

  const state = {
    token: "",
    version: "0.2.0",
    lang: loadSavedLang(),
    currentStep: 1,
    inputMode: "file",
    file: null,
    filePayload: null,
    activeQuickFetch: null,
    sourceKind: "",
    citationContexts: {},
    preview: null,
    entries: [],
    diagnostics: [],
    rawBib: null,
    texFiles: [],
    selectedMain: "",
    extractionReviewRequired: false,
    extractionConfirmed: false,
    recentJobs: [],
    jobId: null,
    job: null,
    acknowledgements: {},
    riskFilter: "all",
    statusFilter: "ALL",
    searchQuery: "",
    collapsePreprintDrift: false,
    expandedKeys: new Set(),
    investigations: new Map(),
    claimChecks: new Map(),
    compareCache: new Map(),
    enrichOpen: false,
    lastEnrichedBib: "",
    lastEnrichedDiff: "",
    revisionOpen: false,
    lastPatchBib: "",
    lastPatchDiff: "",
    pollTimer: null,
    busy: false,
    settingsBefore: null,
    lastHealth: null,
    toastTimer: null,
  };

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "className") node.className = v;
      else if (k === "textContent") node.textContent = v;
      else if (k === "dataset") {
        for (const [dk, dv] of Object.entries(v)) node.dataset[dk] = String(dv);
      } else if (k.startsWith("on") && typeof v === "function") {
        node.addEventListener(k.slice(2).toLowerCase(), v);
      } else if (v === true) {
        node.setAttribute(k, "");
      } else {
        node.setAttribute(k, String(v));
      }
    }
    const list = Array.isArray(children) ? children : [children];
    for (const child of list) {
      if (child === null || child === undefined || child === false) continue;
      node.append(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function loadSavedLang() {
    try {
      const saved = localStorage.getItem("citesieve-lang");
      if (saved === "zh" || saved === "en") return saved;
    } catch {
      /* ignore */
    }
    return "zh";
  }

  function saveLang(lang) {
    try {
      localStorage.setItem("citesieve-lang", lang);
    } catch {
      /* ignore */
    }
  }

  function loadRememberedSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem("citesieve-settings") || "{}");
      if (saved.email && !$("setting-email").value) $("setting-email").value = saved.email;
      if (saved.grobidUrl && !$("setting-grobid-url").value) $("setting-grobid-url").value = saved.grobidUrl;
      if (saved.apiBase && !$("setting-api-base").value) $("setting-api-base").value = saved.apiBase;
      if (saved.apiModel && !$("setting-api-model").value) $("setting-api-model").value = saved.apiModel;
      if (typeof saved.cacheEnabled === "boolean") $("setting-cache-enabled").checked = saved.cacheEnabled;
      if (typeof saved.assistEnabled === "boolean") $("setting-assist-enabled").checked = saved.assistEnabled;
    } catch {
      /* ignore */
    }
  }

  function saveRememberedSettings() {
    try {
      // Never persist secret API keys to localStorage
      localStorage.setItem(
        "citesieve-settings",
        JSON.stringify({
          email: $("setting-email").value.trim(),
          grobidUrl: $("setting-grobid-url").value.trim(),
          apiBase: $("setting-api-base").value.trim(),
          apiModel: $("setting-api-model").value.trim(),
          cacheEnabled: $("setting-cache-enabled").checked,
          assistEnabled: $("setting-assist-enabled").checked,
        })
      );
    } catch {
      /* ignore */
    }
  }

  function t(key, vars = null) {
    return getText(key, state.lang, vars);
  }

  function toast(message) {
    const box = $("toast");
    box.textContent = message;
    box.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      box.hidden = true;
    }, 3400);
  }

  function showError(message, { showSettings = true, retryFn = null } = {}) {
    $("error-text").textContent = sanitizeDisplayText(message);
    const actions = $("error-actions");
    actions.replaceChildren();
    if (retryFn) {
      actions.append(
        el("button", {
          type: "button",
          className: "btn btn-sm btn-secondary",
          textContent: t("action.retry"),
          onClick: () => {
            clearError();
            retryFn();
          },
        })
      );
    }
    if (showSettings) {
      actions.append(
        el("button", {
          type: "button",
          className: "btn btn-sm btn-secondary",
          id: "error-open-settings",
          textContent: t("action.openSettings"),
          onClick: () => {
            clearError();
            openSettingsModal();
          },
        })
      );
    }
    actions.append(
      el("button", {
        type: "button",
        className: "btn-icon-close",
        id: "error-close",
        "aria-label": t("action.cancelBtn"),
        textContent: "×",
        onClick: clearError,
      })
    );
    $("error-banner").hidden = false;
  }

  function clearError() {
    $("error-banner").hidden = true;
  }

  async function apiJson(path, { method = "GET", body = null } = {}) {
    const hasBody = body !== null && body !== undefined;
    const needsToken = method !== "GET" || path.startsWith("/api/jobs");
    const headers = buildRequestHeaders(needsToken ? state.token : "", { json: hasBody });
    const response = await fetch(path, {
      method,
      headers,
      body: hasBody ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
    const text = await response.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { error: text || `HTTP ${response.status}` };
    }
    if (!response.ok) {
      const err = new Error(data.error || data.message || `HTTP ${response.status}`);
      err.status = response.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function currentSettingsPayload() {
    const assistEnabled = $("setting-assist-enabled").checked;
    const provider = assistEnabled
      ? {
          enabled: true,
          base_url: $("setting-api-base").value.trim(),
          model: $("setting-api-model").value.trim(),
          api_key: $("setting-api-key").value.trim(),
        }
      : { enabled: false };

    const cacheChecked = $("setting-cache-enabled").checked;
    const grobidUrl = $("setting-grobid-url").value.trim();
    return {
      lang: state.lang,
      openalex_key: $("setting-openalex-key").value.trim(),
      semantic_scholar_key: $("setting-s2-key").value.trim(),
      github_token: $("setting-github-token").value.trim(),
      email: $("setting-email").value.trim(),
      grobid_url: grobidUrl,
      cache: cacheChecked,
      cache_enabled: cacheChecked,
      provider,
    };
  }

  /* ---------- Language & Stepper Sync ---------- */

  function applyLanguage() {
    document.documentElement.lang = state.lang === "en" ? "en" : "zh-CN";
    document.title = t("page.title");
    for (const node of document.querySelectorAll("[data-i18n]")) {
      const key = node.getAttribute("data-i18n");
      if (key) node.textContent = t(key);
    }
    $("result-search").placeholder = t("input.searchPlaceholder");
    $("arxiv-id-input").placeholder = t("arxiv.placeholder");
    $("lang-toggle").textContent = state.lang === "zh" ? "中 / EN" : "EN / 中";

    updateHealthPill();
    if (state.preview) renderPreviewStep();
    if (state.job) renderTriageStep();
    renderRecentJobs();
    if (state.lastHealth) renderSourceHealthGrid(state.lastHealth);
  }

  function syncStepper() {
    const jobCompleted = state.job?.status === "completed";
    const states = computeStepStates({
      currentStep: state.currentStep,
      hasPreview: Boolean(state.preview),
      hasJob: Boolean(state.jobId && state.job),
      jobCompleted,
    });

    for (const num of [1, 2, 3]) {
      const btn = $(`stepper-${num}`);
      const st = states[num];
      btn.classList.toggle("active", st.active);
      btn.classList.toggle("completed", st.completed);
      btn.disabled = st.disabled;
      if (st.active) btn.setAttribute("aria-current", "step");
      else btn.removeAttribute("aria-current");
    }

    $("step-1-panel").hidden = state.currentStep !== 1;
    $("step-2-panel").hidden = state.currentStep !== 2;
    $("step-3-panel").hidden = state.currentStep !== 3;
  }

  function goToStep(step) {
    if (step === 2 && !state.preview) return;
    if (step === 3 && !state.job) return;
    state.currentStep = step;
    syncStepper();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /* ---------- Step 1: Import & Preview ---------- */

  function setInputMode(mode) {
    state.inputMode = mode === "paste" ? "paste" : "file";
    $("tab-file").classList.toggle("active", state.inputMode === "file");
    $("tab-file").setAttribute("aria-selected", String(state.inputMode === "file"));
    $("tab-paste").classList.toggle("active", state.inputMode === "paste");
    $("tab-paste").setAttribute("aria-selected", String(state.inputMode === "paste"));
    $("pane-file").hidden = state.inputMode !== "file";
    $("pane-paste").hidden = state.inputMode !== "paste";
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function selectFile(file) {
    if (!file) return;
    state.file = file;
    state.filePayload = null;
    $("selected-file-name").textContent = file.name;
    $("selected-file-size").textContent = formatBytes(file.size);
    $("file-selected").hidden = false;
    $("main-tex-picker").hidden = true;
    clearError();
  }

  function readFilePayload(file) {
    return new Promise((resolve, reject) => {
      const lower = (file.name || "").toLowerCase();
      const isBinary = lower.endsWith(".zip") || lower.endsWith(".pdf");
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Failed to read file"));
      if (isBinary) {
        reader.onload = () => {
          const bytes = new Uint8Array(reader.result);
          let binary = "";
          const chunk = 0x8000;
          for (let i = 0; i < bytes.length; i += chunk) {
            binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
          }
          resolve({
            filename: file.name,
            content_base64: btoa(binary),
            format: lower.endsWith(".zip") ? "zip" : "pdf",
          });
        };
        reader.readAsArrayBuffer(file);
      } else {
        reader.onload = () => {
          const ext = lower.endsWith(".bib")
            ? "bib"
            : lower.endsWith(".bbl")
              ? "bbl"
              : lower.endsWith(".tex")
                ? "tex"
                : "txt";
          resolve({
            filename: file.name,
            content: String(reader.result || ""),
            format: ext,
          });
        };
        reader.readAsText(file, "utf-8");
      }
    });
  }

  function populateMainTexSelect(selectEl, texFiles, selectedMain) {
    selectEl.replaceChildren();
    for (const file of texFiles) {
      const opt = el("option", { value: file, textContent: file });
      if (file === selectedMain) opt.selected = true;
      selectEl.append(opt);
    }
  }

  function applyPreviewResponse(data, overrideMainTex = "") {
    state.preview = data;
    state.entries = Array.isArray(data.entries) ? data.entries.map((e) => ({ ...e })) : [];
    state.diagnostics = Array.isArray(data.diagnostics) ? data.diagnostics : [];
    state.rawBib = data.raw_bib ?? null;
    state.sourceKind = String(data.source_kind || "");
    state.citationContexts =
      data.citation_contexts && typeof data.citation_contexts === "object" ? data.citation_contexts : {};
    state.texFiles = Array.isArray(data.tex_files) ? data.tex_files : [];
    state.selectedMain = data.selected_main || "";
    state.extractionReviewRequired = Boolean(data.extraction_review_required);
    state.extractionConfirmed = !state.extractionReviewRequired;

    if (state.texFiles.length > 1) {
      populateMainTexSelect($("main-tex-select"), state.texFiles, state.selectedMain);
      $("main-tex-picker").hidden = false;
    } else {
      $("main-tex-picker").hidden = true;
    }

    if (!state.entries.length && state.texFiles.length > 1 && !overrideMainTex) {
      showError(state.diagnostics[0]?.message || t("zip.multiMainTitle"), { showSettings: false });
      return;
    }

    renderPreviewStep();
    goToStep(2);
  }

  async function runArxivPreview(overrideMainTex = "") {
    clearError();
    const rawValue = ($("arxiv-id-input").value || state.activeQuickFetch?.value || "").trim();
    const spec = parseQuickFetchSpec(rawValue);
    if (!spec) {
      showError(t("arxiv.empty"), { showSettings: false });
      return;
    }
    state.activeQuickFetch = spec;
    const requestBody = { [spec.field]: spec.value };
    if (overrideMainTex) requestBody.main_tex = overrideMainTex;
    const settings = currentSettingsPayload();
    if (settings.grobid_url) requestBody.grobid_url = settings.grobid_url;
    if (settings.provider?.enabled) {
      requestBody.provider = settings.provider;
    }

    const btn = $("arxiv-fetch-btn");
    btn.disabled = true;
    btn.textContent = t("arxiv.fetching");
    try {
      const data = await apiJson("/api/preview", { method: "POST", body: requestBody });
      applyPreviewResponse(data, overrideMainTex);
    } catch (err) {
      if (Array.isArray(err.payload?.tex_files) && err.payload.tex_files.length > 0) {
        state.texFiles = err.payload.tex_files;
        populateMainTexSelect($("main-tex-select"), state.texFiles, err.payload.selected_main || "");
        $("main-tex-picker").hidden = false;
      }
      showError(err.message, {
        showSettings: /api|key|provider|grobid|http|429/i.test(err.message),
        retryFn: () => runArxivPreview(overrideMainTex),
      });
    } finally {
      btn.disabled = false;
      btn.textContent = t("arxiv.fetch");
    }
  }

  async function runPreview(overrideMainTex = "") {
    if (overrideMainTex && state.activeQuickFetch && (state.preview?.arxiv_id || state.preview?.source_kind)) {
      await runArxivPreview(overrideMainTex);
      return;
    }
    clearError();
    state.activeQuickFetch = null;
    let payload = null;
    if (state.inputMode === "file") {
      if (!state.file && !state.filePayload) {
        showError(t("err.noInput"), { showSettings: false });
        return;
      }
      payload = state.filePayload || (await readFilePayload(state.file));
      state.filePayload = payload;
    } else {
      const text = $("paste-input").value.trim();
      if (!text) {
        showError(t("err.noInput"), { showSettings: false });
        return;
      }
      const fmt = $("paste-format").value;
      const inferredExt =
        fmt !== "auto"
          ? fmt
          : /@\w+\s*\{/.test(text)
            ? "bib"
            : /\\(?:bibitem|entry\s*\{)/.test(text)
              ? "bbl"
              : /\\(?:cite|documentclass|begin\{document\})/.test(text)
                ? "tex"
                : "txt";
      payload = {
        filename: `pasted.${inferredExt}`,
        content: text,
        format: inferredExt,
      };
    }

    const requestBody = { ...payload };
    if (overrideMainTex) requestBody.main_tex = overrideMainTex;
    const settings = currentSettingsPayload();
    if (settings.grobid_url) requestBody.grobid_url = settings.grobid_url;
    if (settings.provider?.enabled) {
      requestBody.provider = settings.provider;
    }

    const btn = $("preview-btn");
    btn.disabled = true;
    btn.textContent = t("action.extracting");
    try {
      const data = await apiJson("/api/preview", { method: "POST", body: requestBody });
      applyPreviewResponse(data, overrideMainTex);
    } catch (err) {
      if (Array.isArray(err.payload?.tex_files) && err.payload.tex_files.length > 0) {
        state.texFiles = err.payload.tex_files;
        populateMainTexSelect($("main-tex-select"), state.texFiles, err.payload.selected_main || "");
        $("main-tex-picker").hidden = false;
      }
      showError(err.message, {
        showSettings: /api|key|provider|http|429/i.test(err.message),
        retryFn: () => runPreview(overrideMainTex),
      });
    } finally {
      btn.disabled = false;
      btn.textContent = t("action.extract");
    }
  }

  /* ---------- Step 2: Editable Preview Table ---------- */

  function syncExtractionConfirmation(checked) {
    state.extractionConfirmed = Boolean(checked);
    $("confirm-extraction-top").checked = state.extractionConfirmed;
    $("confirm-extraction-bottom").checked = state.extractionConfirmed;
  }

  function updateRequiredStyle(input) {
    const empty = !String(input.value || "").trim();
    input.classList.toggle("field-missing-required", empty);
  }

  function renderPreviewStep() {
    const filename = state.preview?.filename || "references.bib";
    $("preview-summary-pill").textContent = `${filename} · ${t("preview.count", {
      count: state.entries.length,
    })}`;

    const kindBadge = $("preview-source-kind");
    const kindInfo = sourceKindInfo(state.sourceKind || state.preview?.source_kind, state.lang);
    if (kindInfo) {
      kindBadge.textContent = kindInfo.label;
      kindBadge.className = `source-kind-badge is-${kindInfo.tone}`;
      kindBadge.hidden = false;
    } else {
      kindBadge.hidden = true;
    }

    if (state.texFiles.length > 1) {
      populateMainTexSelect($("step2-tex-select"), state.texFiles, state.selectedMain);
      $("step2-tex-switcher").hidden = false;
    } else {
      $("step2-tex-switcher").hidden = true;
    }

    const diagBox = $("preview-diagnostics");
    if (state.diagnostics.length) {
      diagBox.replaceChildren(
        el("strong", { textContent: t("details.diagnostics") }),
        el(
          "ul",
          {},
          state.diagnostics.map((d) =>
            el("li", {
              textContent: sanitizeDisplayText(typeof d === "string" ? d : d.message || d.code || ""),
            })
          )
        )
      );
      diagBox.hidden = false;
    } else {
      diagBox.hidden = true;
    }

    $("confirm-extraction-top-wrap").hidden = !state.extractionReviewRequired;
    $("confirm-extraction-bottom-wrap").hidden = !state.extractionReviewRequired;
    syncExtractionConfirmation(state.extractionConfirmed);

    const tbody = $("preview-tbody");
    tbody.replaceChildren();

    state.entries.forEach((entry, idx) => {
      const makeFieldInput = (field, labelKey, required = false, placeholder = "") => {
        const val = entry[field] ?? "";
        const input = el("input", {
          type: "text",
          className: `preview-input${required && !String(val).trim() ? " field-missing-required" : ""}`,
          value: String(val),
          placeholder,
          "aria-label": `${t(labelKey)} #${idx + 1}`,
          onInput: (ev) => {
            state.entries[idx][field] = ev.target.value;
            if (required) updateRequiredStyle(ev.target);
          },
        });
        return el("div", { className: "cell-input-group" }, [
          el("label", { className: "field-micro-label", textContent: t(labelKey) }),
          input,
        ]);
      };

      const mergeBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("preview.mergePrev"),
        disabled: idx === 0,
        onClick: () => {
          state.entries = mergePreviewRows(state.entries, idx);
          renderPreviewStep();
        },
      });

      const deleteBtn = el("button", {
        type: "button",
        className: "btn btn-danger-outline btn-xs",
        textContent: t("preview.deleteRow"),
        onClick: () => {
          state.entries.splice(idx, 1);
          renderPreviewStep();
        },
      });

      const tr = el("tr", { dataset: { rowIndex: idx } }, [
        el("td", {}, [makeFieldInput("ID", "field.key", false, `ref_${idx + 1}`)]),
        el("td", {}, [makeFieldInput("title", "field.title", true, t("field.title"))]),
        el("td", {}, [makeFieldInput("author", "field.author", true, t("field.author"))]),
        el("td", {}, [makeFieldInput("year", "field.year", true, "2024")]),
        el("td", {}, [
          makeFieldInput("doi", "field.doi", false, "10.xxxx/..."),
          makeFieldInput("eprint", "field.arxiv", false, "2301.00001"),
          makeFieldInput("url", "field.url", false, "https://..."),
        ]),
        el("td", {}, [el("div", { className: "row-action-stack" }, [mergeBtn, deleteBtn])]),
      ]);
      tbody.append(tr);
    });
  }

  function addPreviewRow() {
    const nextIndex = state.entries.length + 1;
    state.entries.push({
      ID: `ref_${nextIndex}`,
      ENTRYTYPE: "article",
      title: "",
      author: "",
      year: "",
      doi: "",
      eprint: "",
      url: "",
    });
    renderPreviewStep();
  }

  /* ---------- Step 3: Start Audit, Poll, Render Triage ---------- */

  async function startAudit() {
    if (state.busy) return;
    if (!state.entries.length) {
      showError(t("preview.emptyWarning"), { showSettings: false });
      return;
    }
    clearError();
    state.busy = true;
    const topBtn = $("start-audit-top");
    const bottomBtn = $("start-audit-bottom");
    topBtn.disabled = true;
    bottomBtn.disabled = true;
    topBtn.textContent = t("action.starting");
    bottomBtn.textContent = t("action.starting");

    const entries = state.entries.map((entry, idx) => {
      const copy = { ...entry };
      if (!String(copy.ID || "").trim()) copy.ID = `ref_${idx + 1}`;
      if (!String(copy.ENTRYTYPE || "").trim()) copy.ENTRYTYPE = "article";
      if (state.extractionConfirmed) copy._extraction_review = false;
      return copy;
    });

    const payload = buildJobPayload({
      filename: state.preview?.filename || "references.bib",
      entries,
      diagnostics: state.diagnostics,
      rawBib: state.rawBib,
      citationContexts: state.citationContexts,
      sourceKind: state.sourceKind,
      settings: currentSettingsPayload(),
    });

    try {
      const resp = await apiJson("/api/jobs", { method: "POST", body: payload });
      state.jobId = resp.id;
      state.job = resp.job || {
        id: resp.id,
        status: resp.status || "running",
        filename: payload.filename,
        progress: { checked: 0, total: entries.length, phase: "initial" },
        report: null,
        acknowledgements: {},
      };
      state.acknowledgements = { ...(state.job.acknowledgements || {}) };
      state.riskFilter = "all";
      state.statusFilter = "ALL";
      state.searchQuery = "";
      $("result-search").value = "";
      $("status-filter").value = "ALL";
      state.expandedKeys.clear();
      state.investigations.clear();
      state.claimChecks.clear();
      state.enrichOpen = false;
      state.lastEnrichedBib = "";
      state.lastEnrichedDiff = "";
      $("enrich-drawer").hidden = true;
      $("enrich-diff-box").hidden = true;
      state.revisionOpen = false;
      $("revision-drawer").hidden = true;
      $("patch-diff-box").hidden = true;

      renderTriageStep();
      goToStep(3);
      pollJob(state.jobId);
    } catch (err) {
      state.busy = false;
      showError(err.message, { showSettings: true, retryFn: startAudit });
    } finally {
      topBtn.disabled = false;
      bottomBtn.disabled = false;
      topBtn.textContent = t("action.startAudit");
      bottomBtn.textContent = t("action.startAudit");
    }
  }

  async function pollJob(jobId, failures = 0) {
    clearTimeout(state.pollTimer);
    if (!jobId || state.jobId !== jobId) return;
    try {
      const snapshot = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}`);
      if (state.jobId !== jobId) return;
      state.job = snapshot;
      state.acknowledgements = { ...(snapshot.acknowledgements || {}) };
      renderTriageStep();

      if (snapshot.status === "queued" || snapshot.status === "running") {
        state.busy = true;
        state.pollTimer = setTimeout(() => pollJob(jobId, 0), 900);
      } else {
        state.busy = false;
        syncStepper();
        refreshBootstrapRecentJobs();
        if (snapshot.status === "failed" && snapshot.error) {
          showError(snapshot.error, { showSettings: true });
        }
      }
    } catch (err) {
      if (state.jobId !== jobId) return;
      if ((!err.status || err.status >= 500) && failures < 5) {
        const delay = Math.min(8000, 1000 * 2 ** failures);
        state.pollTimer = setTimeout(() => pollJob(jobId, failures + 1), delay);
        return;
      }
      state.busy = false;
      showError(err.message, {
        showSettings: true,
        retryFn: () => pollJob(jobId, 0),
      });
    }
  }

  async function openRecentJob(jobId) {
    clearError();
    clearTimeout(state.pollTimer);
    try {
      const snapshot = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}`);
      state.jobId = snapshot.id || jobId;
      state.job = snapshot;
      state.acknowledgements = { ...(snapshot.acknowledgements || {}) };
      state.riskFilter = "all";
      state.statusFilter = "ALL";
      state.searchQuery = "";
      $("result-search").value = "";
      $("status-filter").value = "ALL";
      state.expandedKeys.clear();
      state.investigations.clear();
      state.claimChecks.clear();
      state.enrichOpen = false;
      state.lastEnrichedBib = "";
      state.lastEnrichedDiff = "";
      $("enrich-drawer").hidden = true;
      $("enrich-diff-box").hidden = true;
      state.revisionOpen = false;
      $("revision-drawer").hidden = true;
      $("patch-diff-box").hidden = true;

      renderTriageStep();
      goToStep(3);
      if (snapshot.status === "queued" || snapshot.status === "running") {
        state.busy = true;
        pollJob(state.jobId);
      } else {
        state.busy = false;
      }
    } catch (err) {
      showError(err.message, { showSettings: false });
    }
  }

  function renderTriageStep() {
    const job = state.job;
    if (!job) return;

    const report = job.report || {};
    const refs = Array.isArray(report.references) ? report.references : [];
    const progress = job.progress || { checked: refs.length, total: refs.length, phase: "" };
    const isRunning = job.status === "queued" || job.status === "running";

    $("job-filename").textContent = job.filename || report.run?.selected_input || "references.bib";
    const statusPill = $("job-status-pill");
    statusPill.className = `status-pill${isRunning ? " is-running" : job.status === "failed" ? " is-failed" : ""}`;
    if (job.status === "running") {
      statusPill.textContent = t("job.running", {
        checked: progress.checked ?? refs.length,
        total: progress.total ?? refs.length,
      });
    } else {
      statusPill.textContent = t(`job.${job.status}`) || job.status;
    }
    $("cancel-job-btn").hidden = !isRunning;

    // Risk counts
    const counts = { high: 0, medium: 0, low: 0, unknown: 0, none: 0 };
    for (const ref of refs) {
      counts[normalizeRiskLevel(ref)] += 1;
    }
    for (const level of Object.keys(counts)) {
      const countEl = $(`count-risk-${level}`);
      if (countEl) countEl.textContent = String(counts[level]);
    }
    for (const card of document.querySelectorAll(".triage-card")) {
      const lvl = card.dataset.risk;
      const selected = state.riskFilter === lvl;
      card.classList.toggle("is-selected", selected);
      card.setAttribute("aria-pressed", String(selected));
    }
    $("clear-risk-filter").hidden = state.riskFilter === "all";

    // Ack progress counter
    const totalRefs = refs.length;
    const ackedCount = refs.filter((r) => isReferenceAcknowledged(r, state.acknowledgements)).length;
    $("ack-progress").textContent = t("triage.ackProgress", { checked: ackedCount, total: totalRefs });

    // Duplicate Citations Collapsible Pill (0px extra height when collapsed)
    const dupGroups = formatDuplicateGroups(report.duplicates, state.lang);
    const dupDrawer = $("duplicates-drawer");
    if (dupGroups.length) {
      $("duplicates-summary").textContent = t("dup.summary", { count: dupGroups.length });
      const dupList = $("duplicates-list");
      dupList.replaceChildren(
        ...dupGroups.map((g) =>
          el("div", { className: "dup-group" }, [
            el("div", { className: "dup-group-head" }, [
              el("span", { className: "dup-basis-badge", textContent: g.basisLabel }),
              ...g.keys.map((k) => el("code", { className: "key-chip", textContent: k })),
            ]),
            g.title ? el("div", { textContent: g.title }) : null,
            el("div", {
              className: "meta-muted",
              textContent: `${t("dup.canonical")}: ${g.canonicalKey}${g.reason ? ` · ${g.reason}` : ""}`,
            }),
          ])
        )
      );
      dupDrawer.hidden = false;
    } else {
      dupDrawer.open = false;
      dupDrawer.hidden = true;
    }

    // Revision Convergence Comparison (v1 -> v2) inside Run Details
    const parentId = job.parent_job_id || job.parent_id || report.revision?.parent_id || "";
    const convKey = parentId && job.id ? `${parentId}->${job.id}` : "";
    const convBanner = $("run-convergence-badge");
    let convShort = "";
    if (convKey) {
      const cachedComp = state.compareCache.get(convKey);
      if (cachedComp) {
        convShort = formatConvergenceSummary(cachedComp, state.lang);
        if (convShort) {
          convBanner.textContent = convShort;
          convBanner.hidden = false;
        } else {
          convBanner.hidden = true;
        }
      } else {
        convBanner.hidden = true;
        if (job.status === "completed") {
          fetchJobComparison(parentId, job.id);
        }
      }
    } else {
      convBanner.hidden = true;
    }

    // Hydrate any report-level claim_checks
    if (report.claim_checks) {
      for (const ref of refs) {
        if (!state.claimChecks.has(ref.key)) {
          const items = normalizeClaimItems(report.claim_checks, ref.key, state.lang);
          if (items.length) state.claimChecks.set(ref.key, { raw: report.claim_checks, items });
        }
      }
    }

    // Run details & diagnostics drawer (single collapsible summary)
    const pct = progress.total ? Math.min(100, Math.round(((progress.checked || 0) / progress.total) * 100)) : isRunning ? 10 : 100;
    $("run-phase-label").textContent = progress.phase || job.status || "";
    $("run-progress-count").textContent = `${progress.checked ?? refs.length} / ${progress.total ?? refs.length}`;
    $("run-progress-fill").value = pct;

    const diagnosticsList = Array.isArray(report.diagnostics) ? report.diagnostics : [];
    const sourceFailuresList = normalizeSourceFailures(report.source_failures);
    const diagCount = diagnosticsList.length;
    const failCount = sourceFailuresList.length;
    $("run-details-meta").textContent = [
      `${progress.checked ?? refs.length}/${progress.total ?? refs.length}`,
      `${t("details.diagnostics")}: ${diagCount}`,
      `${t("details.failures")}: ${failCount}`,
      convShort || "",
    ]
      .filter(Boolean)
      .join(" · ");

    const cov = report.coverage || {};
    const covList = $("run-coverage-list");
    covList.replaceChildren(
      el("dt", { textContent: t("details.checked") }),
      el("dd", { textContent: String(cov.checked_entries ?? refs.length) }),
      el("dt", { textContent: t("details.total") }),
      el("dd", { textContent: String(cov.bibliography_entries ?? progress.total ?? refs.length) }),
      el("dt", { textContent: t("details.unverified") }),
      el("dd", { textContent: String(cov.unverified_entries ?? 0) }),
      el("dt", { textContent: t("details.cacheHits") }),
      el("dd", { textContent: String(report.run?.cache_hits ?? 0) }),
      el("dt", { textContent: t("details.unused") }),
      el("dd", { textContent: String(cov.unused_entries ?? 0) })
    );

    const diagList = $("run-diagnostics-list");
    diagList.replaceChildren();
    if (diagCount) {
      for (const d of diagnosticsList) {
        diagList.append(
          el("li", { textContent: sanitizeDisplayText(typeof d === "string" ? d : d.message || d.code || "") })
        );
      }
    } else {
      diagList.append(el("li", { className: "meta-muted", textContent: t("details.none") }));
    }

    const failList = $("run-failures-list");
    failList.replaceChildren();
    if (failCount) {
      for (const f of sourceFailuresList) {
        const text =
          typeof f === "string"
            ? f
            : `${f.source || "source"}: ${f.reason || f.error || f.message || f.count || ""}`;
        failList.append(el("li", { textContent: sanitizeDisplayText(text) }));
      }
    } else {
      failList.append(el("li", { className: "meta-muted", textContent: t("details.none") }));
    }

    // Revision drawer badge
    const planItems = getReviewPlanItems(job.review_plan);
    const chip = $("revision-count-chip");
    if (planItems.length > 0) {
      chip.textContent = String(planItems.length);
      chip.hidden = false;
    } else {
      chip.hidden = true;
    }
    if (state.revisionOpen) {
      renderRevisionControls();
    }

    renderReferencesList(refs);
    syncStepper();
  }

  function renderReferencesList(refs) {
    const filtered = filterReferences(refs, {
      riskFilter: state.riskFilter,
      statusFilter: state.statusFilter,
      search: state.searchQuery,
      collapsePreprintDrift: state.collapsePreprintDrift,
    });

    const container = $("references-list");
    container.replaceChildren();

    if (!filtered.length) {
      $("references-empty").hidden = false;
      return;
    }
    $("references-empty").hidden = true;

    for (const ref of filtered) {
      container.append(buildReferenceCard(ref));
    }
  }

  function buildReferenceCard(ref) {
    const level = normalizeRiskLevel(ref);
    const isRetracted = Boolean(ref.retracted || ref.api_data?.retracted);
    const isAcked = isReferenceAcknowledged(ref, state.acknowledgements);
    const isExpanded = state.expandedKeys.has(ref.key);

    const headLeft = el("div", { className: "ref-head-left" }, [
      el("span", { className: `risk-badge risk-${level}`, textContent: t(`risk.${level}`) }),
      isRetracted
        ? el("span", { className: "retracted-badge", textContent: t("triage.retracted") })
        : null,
      el("span", {
        className: "status-chip",
        textContent: t(`status.short.${ref.status}`) || ref.status || "",
      }),
      el("code", { className: "key-chip", textContent: ref.key || "—" }),
    ]);

    const texLoc = getTexLocation(ref);
    if (texLoc) {
      headLeft.append(el("span", { className: "loc-chip", textContent: texLoc }));
    }
    if (ref.match_score !== null && ref.match_score !== undefined && Number(ref.match_score) > 0) {
      headLeft.append(
        el("span", {
          className: "score-chip",
          textContent: t("triage.matchScore", { score: formatSimilarity(ref.match_score) }),
        })
      );
    }

    // Quick external links: DOI, Source URL, Google Scholar
    const extLinks = el("div", { className: "ext-links" });
    const doiRaw = ref.api_data?.doi || ref.bib_doi || ref.original_fields?.doi || "";
    const cleanDoi = String(doiRaw).replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").trim();
    if (cleanDoi) {
      const doiUrl = safeHttpUrl(`https://doi.org/${cleanDoi}`);
      if (doiUrl) {
        extLinks.append(
          el("a", {
            className: "ext-link",
            href: doiUrl,
            target: "_blank",
            rel: "noopener noreferrer",
            textContent: t("link.doi"),
          })
        );
      }
    }
    const sourceUrl = safeHttpUrl(ref.api_data?.url || ref.original_fields?.url || "");
    if (sourceUrl) {
      extLinks.append(
        el("a", {
          className: "ext-link",
          href: sourceUrl,
          target: "_blank",
          rel: "noopener noreferrer",
          textContent: t("link.source"),
        })
      );
    }
    extLinks.append(
      el("a", {
        className: "ext-link",
        href: buildScholarUrl(ref),
        target: "_blank",
        rel: "noopener noreferrer",
        textContent: t("link.scholar"),
      })
    );

    const ackCheckbox = el("input", {
      type: "checkbox",
      checked: isAcked,
      onChange: (ev) => toggleAck(ref.key, ev.target.checked),
    });
    const ackLabel = el("label", { className: `ack-label${isAcked ? " is-checked" : ""}` }, [
      ackCheckbox,
      el("span", { textContent: t("triage.reviewed") }),
    ]);

    const headRight = el("div", { className: "ref-head-right" }, [extLinks, ackLabel]);

    const titleText = sanitizeDisplayText(
      ref.bib_title || ref.original_fields?.title || ref.api_data?.title || t("triage.noTitle"),
      { repairHyphen: true }
    );
    const metaParts = [
      formatFieldValue(ref.bib_authors || ref.original_fields?.author, state.lang),
      formatFieldValue(ref.bib_year || ref.original_fields?.year, state.lang),
      ref.original_fields?.journal || ref.original_fields?.booktitle || ref.api_data?.venue || "",
    ].filter((part) => part && part !== t("field.empty"));

    const reasons = [];
    if (Array.isArray(ref.hallucination_risk?.reasons)) {
      for (const r of ref.hallucination_risk.reasons) {
        const clean = sanitizeDisplayText(r);
        if (clean && !reasons.includes(clean)) reasons.push(clean);
      }
    }
    if (Array.isArray(ref.issues)) {
      for (const msg of ref.issues) {
        const clean = sanitizeDisplayText(msg);
        if (clean && !reasons.includes(clean)) reasons.push(clean);
      }
    }

    const expandBtn = el("button", {
      type: "button",
      className: "btn btn-secondary btn-xs",
      textContent: isExpanded ? t("action.collapseEvidence") : t("action.expandEvidence"),
      onClick: () => {
        if (state.expandedKeys.has(ref.key)) state.expandedKeys.delete(ref.key);
        else state.expandedKeys.add(ref.key);
        renderReferencesList(state.job?.report?.references || []);
      },
    });

    const copyBibBtn = el("button", {
      type: "button",
      className: "btn btn-ghost btn-xs",
      textContent: t("action.copyBib"),
      onClick: async () => {
        try {
          await navigator.clipboard.writeText(formatBibtexEntry(ref));
          toast(t("toast.copied"));
        } catch {
          toast(formatBibtexEntry(ref));
        }
      },
    });

    const actionRow = el("div", { className: "ref-card-actions" }, [expandBtn, copyBibBtn]);

    const claimBtn = el("button", {
      type: "button",
      className: "btn btn-secondary btn-xs btn-claim-check",
      textContent: t("claim.action"),
      onClick: () => runClaimCheck(ref, claimBtn),
    });
    actionRow.append(claimBtn);

    if (level === "high" || level === "medium" || level === "unknown") {
      const invBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("action.investigate"),
        onClick: () => runInvestigate(ref, invBtn),
      });
      actionRow.append(invBtn);
    }

    const card = el(
      "article",
      {
        className: `ref-card risk-${level}${isAcked ? " is-acknowledged" : ""}`,
        dataset: { key: ref.key, risk: level },
      },
      [
        el("div", { className: "ref-card-head" }, [headLeft, headRight]),
        el("h3", { className: "ref-title", textContent: titleText }),
        metaParts.length ? el("p", { className: "ref-meta", textContent: metaParts.join(" · ") }) : null,
        reasons.length
          ? el(
              "ul",
              { className: "ref-reasons" },
              reasons.slice(0, 5).map((r) => el("li", { textContent: r }))
            )
          : null,
        actionRow,
      ]
    );

    if (isExpanded) {
      card.append(buildEvidencePanel(ref));
    }

    const claimState = state.claimChecks.get(ref.key);
    if (claimState) {
      const claimItems = normalizeClaimItems(claimState.raw, ref.key, state.lang);
      card.append(buildClaimCheckBox(claimItems));
    }

    const investigation = state.investigations.get(ref.key);
    if (investigation) {
      card.append(buildInvestigationBox(investigation));
    }

    return card;
  }

  function buildEvidencePanel(ref) {
    const diffRows = buildFieldDiffRows(ref, state.lang);
    const table = el("table", { className: "diff-table" }, [
      el("thead", {}, [
        el("tr", {}, [
          el("th", { textContent: t("diff.field") }),
          el("th", { textContent: t("diff.submitted") }),
          el("th", { textContent: t("diff.source") }),
          el("th", { textContent: t("diff.state") }),
        ]),
      ]),
      el(
        "tbody",
        {},
        diffRows.map((row) =>
          el("tr", { className: `state-${row.state}` }, [
            el("td", {
              className: "diff-field-col",
              dataset: { label: t("diff.field") },
              textContent: row.label,
            }),
            el("td", {
              className: "diff-val-col",
              dataset: { label: t("diff.submitted") },
              textContent: row.inputValue,
            }),
            el("td", {
              className: "diff-val-col",
              dataset: { label: t("diff.source") },
              textContent: row.sourceValue,
            }),
            el("td", { className: "diff-state-col", dataset: { label: t("diff.state") } }, [
              el("span", { className: `check-pill state-${row.state}`, textContent: row.stateLabel }),
            ]),
          ])
        )
      ),
    ]);

    const panel = el("div", { className: "evidence-panel" }, [
      el("div", { className: "diff-table-wrap" }, [table]),
    ]);

    // Deduplicated release/publication date records (never rendered twice)
    const releases = deduplicateReleases(ref);
    if (releases.length) {
      panel.append(
        el("div", { className: "release-summary" }, [
          el("strong", { textContent: `${t("triage.releases")}: ` }),
          el("span", {
            textContent: releases
              .map((r) => (r.tag && r.date ? `${r.tag} (${r.date})` : r.tag || r.date))
              .join(" · "),
          }),
        ])
      );
    }

    // Secondary collapsible Raw Trace & Evidence ID drawer
    const trace = Array.isArray(ref.source_trace) ? ref.source_trace : [];
    const followUp = ref.follow_up || null;
    if (ref.evidence_id || trace.length || followUp) {
      const body = el("div", { className: "raw-trace-body" });
      if (ref.evidence_id) {
        body.append(
          el("div", {}, [
            el("strong", { textContent: `${t("triage.evidenceId")}: ` }),
            el("code", { textContent: ref.evidence_id }),
          ])
        );
      }
      if (followUp && followUp.outcome) {
        const followDetail = followUp.explanation || followUp.summary || "";
        body.append(
          el("div", {
            textContent: `${t("triage.followUp")}: ${followUp.outcome}${followDetail ? ` — ${sanitizeDisplayText(followDetail)}` : ""}`,
          })
        );
      }
      if (trace.length) {
        body.append(
          el(
            "ul",
            { className: "trace-list" },
            trace.map((item) => {
              const parts = [
                item.source || "",
                item.outcome || "",
                item.cached || item.cache_used ? "cached" : "",
                item.elapsed_ms ? `${item.elapsed_ms}ms` : "",
                item.reason ? sanitizeDisplayText(item.reason) : "",
              ].filter(Boolean);
              return el("li", { textContent: parts.join(" · ") });
            })
          )
        );
      }
      panel.append(
        el("details", { className: "raw-trace-drawer" }, [
          el("summary", { textContent: t("triage.rawTrace") }),
          body,
        ])
      );
    }

    return panel;
  }

  function buildInvestigationBox(data) {
    const modeLabel = data.mode === "llm" ? t("investigate.llm") : t("investigate.deterministic");
    const box = el("div", { className: "investigate-box" }, [
      el("div", { className: "investigate-head" }, [
        el("strong", { textContent: modeLabel }),
      ]),
      el("p", { textContent: sanitizeDisplayText(data.summary || "") }),
    ]);

    if (Array.isArray(data.next_steps) && data.next_steps.length) {
      box.append(
        el("div", { className: "field-micro-label", textContent: t("investigate.nextSteps") }),
        el(
          "ul",
          {},
          data.next_steps.map((step) => el("li", { textContent: sanitizeDisplayText(step) }))
        )
      );
    }
    if (Array.isArray(data.suggested_queries) && data.suggested_queries.length) {
      box.append(
        el("div", { className: "field-micro-label", textContent: t("investigate.queries") }),
        el(
          "ul",
          {},
          data.suggested_queries.map((q) => el("li", {}, [el("code", { textContent: String(q) })]))
        )
      );
    }
    if (Array.isArray(data.evidence_links) && data.evidence_links.length) {
      const linksRow = el("div", { className: "investigate-links" });
      for (const link of data.evidence_links) {
        const url = safeHttpUrl(typeof link === "string" ? link : link?.url);
        if (!url) continue;
        const label = typeof link === "string" ? url : link.label || link.title || url;
        linksRow.append(
          el("a", {
            className: "ext-link",
            href: url,
            target: "_blank",
            rel: "noopener noreferrer",
            textContent: `${label} ↗`,
          })
        );
      }
      if (linksRow.childNodes.length) box.append(linksRow);
    }
    return box;
  }

  function buildClaimCheckBox(items) {
    const box = el("div", { className: "claim-check-box" });
    if (!items.length) {
      box.append(el("p", { className: "meta-muted", textContent: t("claim.noResult") }));
      box.append(el("p", { className: "claim-disclaimer", textContent: t("claim.disclaimer") }));
      return box;
    }

    for (const item of items) {
      const locText = item.file ? (item.line ? `${item.file}:${item.line}` : item.file) : "";
      const headChildren = [
        el("span", {
          className: `claim-verdict-pill is-${item.verdictTone}`,
          textContent: item.verdictLabel,
        }),
        el("span", {
          className: "status-chip",
          textContent: item.mode === "llm" ? t("claim.llm") : t("claim.deterministic"),
        }),
      ];
      if (item.groundingFailed) {
        headChildren.push(
          el("span", { className: "claim-grounding-pill is-ungrounded", textContent: t("claim.ungrounded") })
        );
      } else if (item.grounded) {
        headChildren.push(
          el("span", { className: "claim-grounding-pill is-grounded", textContent: t("claim.grounded") })
        );
      }
      if (locText) headChildren.push(el("span", { className: "loc-chip", textContent: locText }));
      if (item.section) headChildren.push(el("span", { className: "meta-muted", textContent: item.section }));

      const entryNode = el("div", { className: "claim-item" }, [
        el("div", { className: "claim-head" }, headChildren),
        el("div", { className: "claim-compare-grid" }, [
          el("div", { className: "claim-col" }, [
            el("span", { className: "field-micro-label", textContent: t("claim.manuscript") }),
            el("blockquote", { textContent: item.claimQuote || t("field.empty") }),
          ]),
          el("div", { className: "claim-col" }, [
            el("span", {
              className: "field-micro-label",
              textContent: item.abstractSource ? `${t("claim.abstract")} (${item.abstractSource})` : t("claim.abstract"),
            }),
            el("blockquote", { textContent: item.abstractQuote || t("field.empty") }),
          ]),
        ]),
        item.rationale ? el("p", { className: "claim-rationale", textContent: item.rationale }) : null,
      ]);
      box.append(entryNode);
    }

    box.append(el("p", { className: "claim-disclaimer", textContent: items[0]?.disclaimer || t("claim.disclaimer") }));
    return box;
  }

  async function runClaimCheck(ref, button) {
    if (!state.jobId) return;
    button.disabled = true;
    button.textContent = t("claim.checking");
    try {
      const settings = currentSettingsPayload();
      const body = {
        keys: [ref.key],
        lang: state.lang,
      };
      if (settings.provider?.enabled) body.provider = settings.provider;
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/claims`, {
        method: "POST",
        body,
      });
      const items = normalizeClaimItems(resp, ref.key, state.lang);
      state.claimChecks.set(ref.key, { raw: resp, items });
      renderReferencesList(state.job?.report?.references || []);
    } catch (err) {
      showError(err.message, { showSettings: /api|key|provider/i.test(err.message) });
    } finally {
      button.disabled = false;
      button.textContent = t("claim.action");
    }
  }

  async function fetchJobComparison(parentId, childId) {
    const convKey = `${parentId}->${childId}`;
    if (state.compareCache.has(convKey)) return;
    state.compareCache.set(convKey, {}); // prevent duplicate in-flight polls
    try {
      const data = await apiJson(
        `/api/jobs/${encodeURIComponent(parentId)}/compare/${encodeURIComponent(childId)}`
      );
      state.compareCache.set(convKey, data);
      if (state.jobId === childId) renderTriageStep();
    } catch {
      state.compareCache.delete(convKey);
    }
  }

  function renderDiffLinesInto(codeEl, diffText, emptyMessage) {
    codeEl.replaceChildren();
    const lines = String(diffText || "").split("\n");
    if (!diffText || !lines.filter(Boolean).length) {
      codeEl.append(el("span", { className: "meta-muted", textContent: emptyMessage }));
      return;
    }
    for (const line of lines) {
      let cls = "diff-line";
      if (line.startsWith("+") && !line.startsWith("+++")) cls += " is-add";
      else if (line.startsWith("-") && !line.startsWith("---")) cls += " is-del";
      else if (line.startsWith("@@")) cls += " is-hunk";
      codeEl.append(el("span", { className: cls, textContent: line }));
    }
  }

  async function runEnrich() {
    if (!state.jobId) return;
    clearError();
    const btn = $("run-enrich-btn");
    btn.disabled = true;
    btn.textContent = t("enrich.generating");
    try {
      const venueStyle = $("enrich-venue-style").value || "preserve";
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/enrich`, {
        method: "POST",
        body: { venue_style: venueStyle, lang: state.lang },
      });
      const changes = Array.isArray(resp.changes) ? resp.changes : [];
      const patch = resp.bib_patch || {};
      state.lastEnrichedBib = patch.patched_bib || "";
      state.lastEnrichedDiff = patch.unified_diff || "";
      $("enrich-summary-text").textContent = changes.length
        ? t("enrich.summaryCount", { count: changes.length })
        : t("enrich.noChanges");
      renderDiffLinesInto($("enrich-diff-code"), state.lastEnrichedDiff, t("enrich.noChanges"));
      $("enrich-diff-box").hidden = false;
    } catch (err) {
      showError(err.message, { showSettings: false });
    } finally {
      btn.disabled = false;
      btn.textContent = t("enrich.generate");
    }
  }

  async function runInvestigate(ref, button) {
    button.disabled = true;
    button.textContent = t("action.investigating");
    try {
      const settings = currentSettingsPayload();
      const resp = await apiJson("/api/assist/investigate", {
        method: "POST",
        body: {
          job_id: state.jobId,
          key: ref.key,
          entry: ref.original_fields || {},
          result: ref,
          lang: state.lang,
          provider: settings.provider?.enabled ? settings.provider : undefined,
        },
      });
      state.investigations.set(ref.key, resp);
      renderReferencesList(state.job?.report?.references || []);
    } catch (err) {
      showError(err.message, { showSettings: true });
    } finally {
      button.disabled = false;
      button.textContent = t("action.investigate");
    }
  }

  async function toggleAck(key, acknowledged) {
    if (!state.jobId) return;
    const previous = state.acknowledgements[key];
    state.acknowledgements[key] = { acknowledged };
    renderTriageStep();
    try {
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/ack`, {
        method: "POST",
        body: { key, acknowledged },
      });
      if (resp.acknowledgements) {
        state.acknowledgements = { ...resp.acknowledgements };
      }
      renderTriageStep();
    } catch (err) {
      if (previous === undefined) delete state.acknowledgements[key];
      else state.acknowledgements[key] = previous;
      renderTriageStep();
      showError(err.message, { showSettings: false });
    }
  }

  /* ---------- Revision & Patch Drawer ---------- */

  function getReviewPlanItems(plan) {
    if (!plan || typeof plan !== "object") return [];
    const primary = Array.isArray(plan.items) ? plan.items : [];
    const partial = Array.isArray(plan.partial_appendix) ? plan.partial_appendix : [];
    return [...primary, ...partial];
  }

  function renderRevisionControls() {
    const container = $("revision-controls");
    container.replaceChildren();
    const items = getReviewPlanItems(state.job?.review_plan);
    const actionable = items.filter(
      (item) =>
        (Array.isArray(item.recommendations) && item.recommendations.length > 0) ||
        (Array.isArray(item.options) && item.options.length > 0) ||
        (item.suggested_fields && Object.keys(item.suggested_fields).length > 0)
    );

    if (!actionable.length) {
      container.append(el("p", { className: "meta-muted", textContent: t("revision.empty") }));
      return;
    }

    for (const item of actionable) {
      const card = el("div", { className: "revision-item", dataset: { key: item.key } }, [
        el("div", { className: "revision-item-head" }, [
          el("code", { className: "key-chip", textContent: item.key }),
          el("span", {
            className: "meta-muted",
            textContent: sanitizeDisplayText(item.summary || item.category_label || item.category || ""),
          }),
        ]),
      ]);

      // Field recommendations checkboxes
      if (Array.isArray(item.recommendations) && item.recommendations.length) {
        item.recommendations.forEach((rec, recIdx) => {
          const cb = el("input", {
            type: "checkbox",
            className: "rev-rec-checkbox",
            dataset: { key: item.key, recIndex: recIdx, field: rec.field || "", to: rec.to ?? "" },
          });
          const labelText = `${fieldLabel(rec.field, state.lang)}: ${formatFieldValue(rec.from, state.lang)} → ${formatFieldValue(rec.to, state.lang)}`;
          card.append(
            el("label", { className: "revision-check-row" }, [cb, el("span", { textContent: labelText })])
          );
        });
      } else if (item.suggested_fields && typeof item.suggested_fields === "object") {
        for (const [field, toVal] of Object.entries(item.suggested_fields)) {
          if (toVal === null || toVal === undefined || toVal === "") continue;
          const cb = el("input", {
            type: "checkbox",
            className: "rev-field-checkbox",
            dataset: { key: item.key, field, to: String(toVal) },
          });
          card.append(
            el("label", { className: "revision-check-row" }, [
              cb,
              el("span", { textContent: `${fieldLabel(field, state.lang)} → ${formatFieldValue(toVal, state.lang)}` }),
            ])
          );
        }
      }

      // Vertically stacked .revision-choice edition select (never squashed!)
      if (Array.isArray(item.options) && item.options.length) {
        const selectId = `rev-opt-${item.key.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
        const select = el("select", {
          id: selectId,
          className: "rev-option-select",
          dataset: { key: item.key },
        });
        select.append(el("option", { value: "", textContent: t("revision.keepOriginal") }));
        for (const opt of item.options) {
          const blocked = Array.isArray(opt.blocked_reasons) && opt.blocked_reasons.length > 0;
          const optLabel = [
            opt.label || opt.source || opt.option_id || "Edition",
            opt.fields?.year || "",
            opt.fields?.venue || "",
            blocked ? `(${opt.blocked_reasons[0]})` : "",
          ]
            .filter(Boolean)
            .join(" · ");
          select.append(
            el("option", {
              value: opt.option_id || "",
              textContent: optLabel,
              disabled: blocked || Boolean(opt.revision_blocked_reason),
            })
          );
        }
        card.append(
          el("div", { className: "revision-choice" }, [
            el("label", {
              className: "revision-choice-label",
              for: selectId,
              textContent: t("revision.selectEdition"),
            }),
            select,
          ])
        );
      }

      container.append(card);
    }
  }

  function collectRevisionSelections() {
    const selections = [];
    for (const cb of document.querySelectorAll(".rev-rec-checkbox:checked")) {
      selections.push({
        key: cb.dataset.key,
        recommendation: Number(cb.dataset.recIndex),
      });
    }
    for (const cb of document.querySelectorAll(".rev-field-checkbox:checked")) {
      selections.push({
        key: cb.dataset.key,
        field: cb.dataset.field,
        to: cb.dataset.to,
      });
    }
    for (const sel of document.querySelectorAll(".rev-option-select")) {
      if (sel.value) {
        selections.push({
          key: sel.dataset.key,
          option_id: sel.value,
        });
      }
    }
    return selections;
  }

  function renderUnifiedDiff(diffText, skipped = []) {
    renderDiffLinesInto($("patch-diff-code"), diffText, t("revision.noDiff"));

    const skipBox = $("patch-skipped");
    if (Array.isArray(skipped) && skipped.length) {
      skipBox.textContent = skipped
        .map((s) => (typeof s === "string" ? s : `${s.key || ""}: ${s.reason || ""}`))
        .join(" · ");
      skipBox.hidden = false;
    } else {
      skipBox.hidden = true;
    }
    $("patch-diff-box").hidden = false;
  }

  async function runRevise({ mode = "preview", rerun = false } = {}) {
    if (!state.jobId) return;
    const selections = collectRevisionSelections();
    if (!selections.length) {
      showError(t("revision.noSelections"), { showSettings: false });
      return;
    }
    clearError();
    try {
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/revise`, {
        method: "POST",
        body: { mode, selections, rerun },
      });
      const patch = resp.bib_patch || {};
      state.lastPatchBib = patch.patched_bib || "";
      state.lastPatchDiff = patch.unified_diff || "";
      renderUnifiedDiff(state.lastPatchDiff, patch.skipped || []);

      if (mode === "apply" && !rerun && state.lastPatchBib) {
        downloadTextBlob(state.lastPatchBib, "references.revised.bib", "text/plain;charset=utf-8");
        toast(t("toast.exported"));
      }
      if (resp.child_job_id) {
        state.jobId = resp.child_job_id;
        state.expandedKeys.clear();
        state.investigations.clear();
        state.claimChecks.clear();
        state.enrichOpen = false;
        state.lastEnrichedBib = "";
        state.lastEnrichedDiff = "";
        $("enrich-drawer").hidden = true;
        $("enrich-diff-box").hidden = true;
        state.revisionOpen = false;
        $("revision-drawer").hidden = true;
        $("patch-diff-box").hidden = true;
        pollJob(state.jobId);
      }
    } catch (err) {
      showError(err.message, { showSettings: false });
    }
  }

  /* ---------- Exports & Re-run ---------- */

  function downloadTextBlob(content, filename, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function downloadExport(fmt) {
    if (!state.jobId) {
      showError(t("err.noJob"), { showSettings: false });
      return;
    }
    clearError();
    $("export-menu").open = false;
    try {
      const url = `/api/jobs/${encodeURIComponent(state.jobId)}/export/${encodeURIComponent(fmt)}?lang=${encodeURIComponent(state.lang)}`;
      const response = await fetch(url, {
        method: "GET",
        headers: buildRequestHeaders(state.token),
        cache: "no-store",
      });
      if (!response.ok) {
        const text = await response.text();
        let msg = `Export failed (${response.status})`;
        try {
          msg = JSON.parse(text).error || msg;
        } catch {
          /* ignore */
        }
        throw new Error(msg);
      }
      const blob = await response.blob();
      const disp = response.headers.get("Content-Disposition") || "";
      const fallbackNames = {
        html: "citesieve-report.html",
        md: "citesieve-report.md",
        bib: "references.revised.bib",
        patch: "references.patch",
        csv: "citesieve-review-plan.csv",
        json: "citesieve-report.json",
      };
      const filename = parseContentDispositionFilename(disp, fallbackNames[fmt] || `citesieve.${fmt}`);
      const dlUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = dlUrl;
      a.download = filename;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(dlUrl), 1000);
      toast(t("toast.exported"));
    } catch (err) {
      showError(err.message, { showSettings: false });
    }
  }

  async function cancelActiveJob() {
    if (!state.jobId) return;
    try {
      await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/cancel`, {
        method: "POST",
        body: {},
      });
      toast(t("toast.cancelled"));
      pollJob(state.jobId);
    } catch (err) {
      showError(err.message, { showSettings: false });
    }
  }

  async function continueUnverified() {
    if (!state.jobId) return;
    $("rerun-menu").open = false;
    try {
      await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/continue`, {
        method: "POST",
        body: {},
      });
      toast(t("toast.followupStarted"));
      state.busy = true;
      pollJob(state.jobId);
    } catch (err) {
      showError(err.message, { showSettings: true });
    }
  }

  /* ---------- Source Health & Settings Modal ---------- */

  function updateHealthPill() {
    const dot = $("health-dot");
    const label = $("health-pill-text");
    if (!state.lastHealth) {
      dot.className = "health-dot";
      label.textContent = t("health.ready");
      return;
    }
    const items = normalizeHealthItems(state.lastHealth, state.lang).filter((i) => !i.isConfig);
    if (!items.length) {
      dot.className = "health-dot";
      label.textContent = t("health.ready");
      return;
    }
    const ok = items.filter((i) => i.ok).length;
    if (ok === items.length) {
      dot.className = "health-dot";
      label.textContent = t("health.ok", { ok, total: items.length });
    } else if (ok > 0) {
      dot.className = "health-dot is-warn";
      label.textContent = t("health.warn", { ok, total: items.length });
    } else {
      dot.className = "health-dot is-error";
      label.textContent = t("health.error");
    }
  }

  function renderSourceHealthGrid(healthData) {
    const grid = $("source-health-grid");
    grid.replaceChildren();
    const items = normalizeHealthItems(healthData, state.lang);
    if (!items.length) {
      grid.append(el("span", { className: "meta-muted", textContent: t("settings.healthIdle") }));
      return;
    }
    for (const item of items) {
      const cls = item.ok ? "is-ok" : item.isConfig ? "is-warn" : "is-fail";
      grid.append(
        el("div", { className: "health-item" }, [
          el("span", { textContent: item.name }),
          el("span", {
            className: `health-status-tag ${cls}`,
            textContent: item.detail || (item.ok ? "OK" : "Unavailable"),
          }),
        ])
      );
    }
  }

  async function runHealthCheck() {
    const btn = $("check-health-btn");
    btn.disabled = true;
    $("health-dot").className = "health-dot is-checking";
    $("health-pill-text").textContent = t("health.checking");
    try {
      const settings = currentSettingsPayload();
      const body = { timeout: 5.0, settings };
      if (settings.grobid_url) body.grobid_url = settings.grobid_url;
      const data = await apiJson("/api/sources/health", {
        method: "POST",
        body,
      });
      state.lastHealth = data;
      renderSourceHealthGrid(data);
      updateHealthPill();
    } catch (err) {
      $("health-dot").className = "health-dot is-error";
      $("health-pill-text").textContent = t("health.error");
      showError(err.message, { showSettings: false });
    } finally {
      btn.disabled = false;
    }
  }

  const settingInputIds = [
    "setting-openalex-key",
    "setting-email",
    "setting-s2-key",
    "setting-github-token",
    "setting-grobid-url",
    "setting-cache-enabled",
    "setting-assist-enabled",
    "setting-api-base",
    "setting-api-model",
    "setting-api-key",
  ];

  function snapshotSettings() {
    return Object.fromEntries(
      settingInputIds.map((id) => {
        const node = $(id);
        return [id, node.type === "checkbox" ? node.checked : node.value];
      })
    );
  }

  function restoreSettings(snap) {
    for (const [id, val] of Object.entries(snap || {})) {
      const node = $(id);
      if (!node) continue;
      if (typeof val === "boolean") node.checked = val;
      else node.value = val;
    }
  }

  function openSettingsModal(triggerHealth = false) {
    state.settingsBefore = snapshotSettings();
    const dlg = $("settings-dialog");
    dlg.returnValue = "";
    dlg.showModal();
    if (triggerHealth) runHealthCheck();
  }

  /* ---------- Recent Jobs Rendering ---------- */

  function renderRecentJobs() {
    const strip = $("recent-jobs-strip");
    const stripList = $("recent-jobs-list");
    const drawerList = $("run-recent-jobs");
    stripList.replaceChildren();
    drawerList.replaceChildren();

    if (!state.recentJobs.length) {
      strip.hidden = true;
      drawerList.append(el("span", { className: "meta-muted", textContent: t("details.none") }));
      return;
    }
    strip.hidden = false;

    for (const job of state.recentJobs.slice(0, 8)) {
      const label = `${job.filename || job.id} · ${t(`job.${job.status}`) || job.status}`;
      const makeBtn = () =>
        el("button", {
          type: "button",
          className: "recent-job-chip",
          textContent: label,
          onClick: () => openRecentJob(job.id),
        });
      stripList.append(makeBtn());
      drawerList.append(makeBtn());
    }
  }

  async function refreshBootstrapRecentJobs() {
    try {
      const data = await apiJson("/api/bootstrap");
      if (data.token) state.token = data.token;
      if (Array.isArray(data.recent_jobs)) {
        state.recentJobs = data.recent_jobs;
        renderRecentJobs();
      }
    } catch {
      /* ignore background refresh failure */
    }
  }

  /* ---------- Wire DOM Events ---------- */

  $("brand-home").addEventListener("click", (ev) => {
    ev.preventDefault();
    goToStep(1);
  });

  $("stepper-1").addEventListener("click", () => goToStep(1));
  $("stepper-2").addEventListener("click", () => goToStep(2));
  $("stepper-3").addEventListener("click", () => goToStep(3));

  $("health-pill").addEventListener("click", () => openSettingsModal(true));
  $("settings-open").addEventListener("click", () => openSettingsModal(false));
  $("guide-open").addEventListener("click", () => $("guide-dialog").showModal());

  $("lang-toggle").addEventListener("click", () => {
    state.lang = state.lang === "zh" ? "en" : "zh";
    saveLang(state.lang);
    applyLanguage();
  });

  $("settings-dialog").addEventListener("close", () => {
    const dlg = $("settings-dialog");
    if (dlg.returnValue !== "save") {
      restoreSettings(state.settingsBefore);
      state.settingsBefore = null;
      return;
    }
    state.settingsBefore = null;
    saveRememberedSettings();
    toast(t("toast.settingsSaved"));
  });

  $("check-health-btn").addEventListener("click", runHealthCheck);

  // Input tabs & dropzone
  $("arxiv-quick-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    runArxivPreview();
  });
  $("tab-file").addEventListener("click", () => setInputMode("file"));
  $("tab-paste").addEventListener("click", () => setInputMode("paste"));

  const dropzone = $("dropzone");
  dropzone.addEventListener("dragover", (ev) => {
    ev.preventDefault();
    dropzone.classList.add("is-dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("is-dragover"));
  dropzone.addEventListener("drop", (ev) => {
    ev.preventDefault();
    dropzone.classList.remove("is-dragover");
    const file = ev.dataTransfer?.files?.[0];
    if (file) selectFile(file);
  });

  $("file-input").addEventListener("change", (ev) => {
    const file = ev.target.files?.[0];
    if (file) selectFile(file);
  });

  $("clear-file-btn").addEventListener("click", () => {
    state.file = null;
    state.filePayload = null;
    $("file-input").value = "";
    $("file-selected").hidden = true;
    $("main-tex-picker").hidden = true;
  });

  $("repreview-main-tex").addEventListener("click", () => {
    const mainTex = $("main-tex-select").value;
    if (mainTex) runPreview(mainTex);
  });

  $("step2-tex-select").addEventListener("change", (ev) => {
    const mainTex = ev.target.value;
    if (mainTex) runPreview(mainTex);
  });

  $("preview-btn").addEventListener("click", () => runPreview());

  $("try-sample-btn").addEventListener("click", async () => {
    setInputMode("paste");
    $("paste-format").value = "bib";
    $("paste-input").value = SAMPLE_BIBTEX;
    toast(t("toast.sampleLoaded"));
    await runPreview();
  });

  // Step 2 actions
  $("back-to-step1").addEventListener("click", () => goToStep(1));
  $("add-row-top").addEventListener("click", addPreviewRow);
  $("add-row-bottom").addEventListener("click", addPreviewRow);
  $("confirm-extraction-top").addEventListener("change", (ev) =>
    syncExtractionConfirmation(ev.target.checked)
  );
  $("confirm-extraction-bottom").addEventListener("change", (ev) =>
    syncExtractionConfirmation(ev.target.checked)
  );
  $("start-audit-top").addEventListener("click", startAudit);
  $("start-audit-bottom").addEventListener("click", startAudit);

  // Step 3 Triage, Filters & Actions
  for (const card of document.querySelectorAll(".triage-card")) {
    card.addEventListener("click", () => {
      const risk = card.dataset.risk;
      state.riskFilter = state.riskFilter === risk ? "all" : risk;
      renderTriageStep();
    });
  }

  $("clear-risk-filter").addEventListener("click", () => {
    state.riskFilter = "all";
    renderTriageStep();
  });

  $("result-search").addEventListener("input", (ev) => {
    state.searchQuery = ev.target.value;
    renderReferencesList(state.job?.report?.references || []);
  });

  $("status-filter").addEventListener("change", (ev) => {
    state.statusFilter = ev.target.value;
    renderReferencesList(state.job?.report?.references || []);
  });

  $("collapse-preprint-drift").addEventListener("change", (ev) => {
    state.collapsePreprintDrift = ev.target.checked;
    renderReferencesList(state.job?.report?.references || []);
  });

  $("reset-filters-btn").addEventListener("click", () => {
    state.riskFilter = "all";
    state.statusFilter = "ALL";
    state.searchQuery = "";
    state.collapsePreprintDrift = false;
    $("result-search").value = "";
    $("status-filter").value = "ALL";
    $("collapse-preprint-drift").checked = false;
    renderTriageStep();
  });

  $("cancel-job-btn").addEventListener("click", cancelActiveJob);
  $("rerun-continue-btn").addEventListener("click", continueUnverified);
  $("rerun-revise-btn").addEventListener("click", () => {
    $("rerun-menu").open = false;
    state.revisionOpen = true;
    $("revision-drawer").hidden = false;
    renderRevisionControls();
    $("revision-drawer").scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  $("rerun-edit-btn").addEventListener("click", () => {
    $("rerun-menu").open = false;
    goToStep(2);
  });

  $("toggle-enrich-btn").addEventListener("click", () => {
    state.enrichOpen = !state.enrichOpen;
    $("enrich-drawer").hidden = !state.enrichOpen;
    if (state.enrichOpen) {
      state.revisionOpen = false;
      $("revision-drawer").hidden = true;
    }
  });

  $("close-enrich-btn").addEventListener("click", () => {
    state.enrichOpen = false;
    $("enrich-drawer").hidden = true;
  });

  $("run-enrich-btn").addEventListener("click", runEnrich);

  $("copy-enriched-diff-btn").addEventListener("click", async () => {
    if (!state.lastEnrichedDiff) return;
    try {
      await navigator.clipboard.writeText(state.lastEnrichedDiff);
      toast(t("toast.copied"));
    } catch {
      /* ignore */
    }
  });

  $("download-enriched-patch-btn").addEventListener("click", () => {
    if (!state.lastEnrichedDiff) return;
    downloadTextBlob(state.lastEnrichedDiff, "references.enriched.patch", "text/plain;charset=utf-8");
    toast(t("toast.exported"));
  });

  $("download-enriched-bib-btn").addEventListener("click", () => {
    if (!state.lastEnrichedBib) return;
    downloadTextBlob(state.lastEnrichedBib, "references.enriched.bib", "text/plain;charset=utf-8");
    toast(t("toast.exported"));
  });

  $("toggle-revision-btn").addEventListener("click", () => {
    state.revisionOpen = !state.revisionOpen;
    $("revision-drawer").hidden = !state.revisionOpen;
    if (state.revisionOpen) {
      state.enrichOpen = false;
      $("enrich-drawer").hidden = true;
      renderRevisionControls();
    }
  });

  $("close-revision-btn").addEventListener("click", () => {
    state.revisionOpen = false;
    $("revision-drawer").hidden = true;
  });

  $("preview-patch-btn").addEventListener("click", () => runRevise({ mode: "preview", rerun: false }));
  $("apply-patch-btn").addEventListener("click", () => runRevise({ mode: "apply", rerun: false }));
  $("apply-rerun-btn").addEventListener("click", () => runRevise({ mode: "apply", rerun: true }));

  $("copy-diff-btn").addEventListener("click", async () => {
    if (!state.lastPatchDiff) return;
    try {
      await navigator.clipboard.writeText(state.lastPatchDiff);
      toast(t("toast.copied"));
    } catch {
      /* ignore */
    }
  });

  $("download-patched-bib-btn").addEventListener("click", () => {
    if (!state.lastPatchBib) return;
    downloadTextBlob(state.lastPatchBib, "references.revised.bib", "text/plain;charset=utf-8");
    toast(t("toast.exported"));
  });

  // Exports
  $("export-html-btn").addEventListener("click", () => downloadExport("html"));
  $("export-md-btn").addEventListener("click", () => downloadExport("md"));
  $("export-bib-btn").addEventListener("click", () => downloadExport("bib"));
  $("export-patch-btn").addEventListener("click", () => downloadExport("patch"));
  $("export-csv-btn").addEventListener("click", () => downloadExport("csv"));
  $("export-json-btn").addEventListener("click", () => downloadExport("json"));

  // Close open dropdowns on outside click or Escape
  document.addEventListener("click", (ev) => {
    for (const id of ["export-menu", "rerun-menu", "duplicates-drawer"]) {
      const menu = $(id);
      if (menu && menu.open && !menu.contains(ev.target)) menu.open = false;
    }
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    for (const id of ["export-menu", "rerun-menu", "duplicates-drawer"]) {
      const menu = $(id);
      if (menu && menu.open) menu.open = false;
    }
  });

  /* ---------- Bootstrap ---------- */

  loadRememberedSettings();
  applyLanguage();
  syncStepper();

  apiJson("/api/bootstrap")
    .then((data) => {
      state.token = data.token || "";
      state.version = data.version || "0.2.0";
      $("app-version").textContent = `v${state.version}`;
      if (!localStorage.getItem("citesieve-lang") && (data.lang === "zh" || data.lang === "en")) {
        state.lang = data.lang;
        applyLanguage();
      }
      if (Array.isArray(data.recent_jobs)) {
        state.recentJobs = data.recent_jobs;
        renderRecentJobs();
      }
      if (data.sources_configured || data.health) {
        state.lastHealth = data.health || { env_configured: data.sources_configured };
        renderSourceHealthGrid(state.lastHealth);
        updateHealthPill();
      }
    })
    .catch(() => {
      showError(t("err.connect"), { showSettings: false, retryFn: () => window.location.reload() });
    });
}

/* ==========================================================================
   Dual Export (Browser + Node CommonJS)
   ========================================================================== */

const CiteSieveUI = {
  RISK_SORT_ORDER,
  SAMPLE_BIBTEX,
  I18N,
  getText,
  fieldLabel,
  normalizeSourceFailures,
  normalizeRiskLevel,
  sortReferencesByRisk,
  formatSimilarity,
  sanitizeDisplayText,
  formatFieldValue,
  matchesSearch,
  isBenignPreprintYearDrift,
  filterReferences,
  buildFieldDiffRows,
  deduplicateReleases,
  buildRequestHeaders,
  safeHttpUrl,
  buildScholarUrl,
  computeStepStates,
  mergePreviewRows,
  formatBibtexEntry,
  isReferenceAcknowledged,
  normalizeHealthItems,
  parseQuickFetchSpec,
  sourceKindInfo,
  formatDuplicateGroups,
  normalizeClaimItems,
  formatConvergenceSummary,
  buildJobPayload,
  getTexLocation,
  parseContentDispositionFilename,
};

if (typeof module !== "undefined" && module.exports) {
  module.exports = CiteSieveUI;
} else if (typeof window !== "undefined") {
  window.CiteSieveUI = CiteSieveUI;
}

if (typeof document !== "undefined" && document.getElementById("step-1-panel")) {
  initWorkbench();
}
