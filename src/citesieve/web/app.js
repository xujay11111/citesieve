"use strict";

/* ==========================================================================
   CiteSieve Web Workbench — Pure Logic & Interactive Controller
   Zero external dependencies · Dual Browser / Node CommonJS export for tests
   ========================================================================== */

const reviewTools = typeof module !== "undefined" && module.exports
  ? require("./review.js") : CiteSieveReview;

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
    "review.queue": "待复核引用",
    "review.scope": "选择复核范围",
    "review.all": "全部",
    "review.priority": "优先复核",
    "review.unresolved": "待核实",
    "review.minor": "书目瑕疵",
    "review.groupDone": "本组已确认，其他组还有 {n} 条待复核。",
    "review.start": "逐条复核 · {n}",
    "review.done": "本次待复核条目已全部确认。",
    "review.list": "← 返回列表",
    "review.position": "待复核 {i} / {n}",
    "review.prev": "上一条",
    "review.next": "下一条",
    "review.confirm": "确认并继续",
    "review.last": "确认本条",
    "review.saving": "正在保存…",
    "review.reset": "补查结果有变，{n} 条引用需要重新确认。",
    "review.retraction": "查看撤稿通知，确认是否需要替换引用。",
    "review.identifier": "请到出版方页面核对标识符与引用版本。",
    "review.title": "核对题名差异，确认标识符是否指向所引论文。",
    "review.author": "对照原始署名，核对作者及顺序。",
    "review.ambiguous": "多条记录同分，请对照原文核对标识符和发表版本。",
    "review.ties": "并列候选",
    "review.matches": "多来源一致",
    "review.matchesWhy": "题名、作者顺序、年份和会议一致",
    "review.via": "DBLP（经 OpenReview）",
    "review.candidate": "相似题名的年份与署名有冲突，请补充 DOI 或原文链接。",
    "review.extraction": "先对照原文，检查提取的题名和标识符。",
    "review.retry": "部分查询失败，请查阅原始来源或稍后补查。",
    "review.locator": "打开候选 DOI，对照原文确认题名和作者。",
    "locator.source": "Crossref 卷页候选",
    "locator.candidate": "卷页、作者和年份吻合，仍需核对缺失的题名。",
    "locator.conflict": "候选与原引用有差异，请核对下方标出的字段。",
    "locator.ambiguous": "找到多个候选，请对照原文确认。",
    "locator.empty": "未找到足够吻合的卷页记录。",
    "locator.failed": "卷页检索未完成，暂时无法核实。",
    "locator.pending": "待核对",
    "locator.page": "首页或文章号",
    "locator.optional": "题名可选，可按卷页查找",
    "locator.retained": "本次检索失败，以下为上次的候选。",
    "locator.retracted": "候选有撤稿标记，请核对出版方公告。",
    "review.manual": "请补充可核实的 DOI、出版方链接或其他原始出处。",
    "review.version": "确认实际引用的版本，再核对年份和发布渠道。",
    "review.fields": "对照来源核对有差异的字段。",
    "review.source": "核对依据 · {source}",
    "review.noSource": "尚未匹配到来源记录",
    "review.doiMiss": "Crossref 与 DataCite 均未查到该 DOI",
    "review.affected": "部分查询失败 · {names}",
    "review.candidates": "已排除的相似题名",
    "review.issues": "更多核查细节",
    "review.biblio": "书目字段存在差异，请对照来源确认。",
    "review.incomplete": "尚缺来源证据，请核实原始出处。",
    "review.unverified": "其中 {n} 条核验未完成",
    "review.affectedCount": "{n} 条受影响",
    "review.recovered": "已有其他证据或已补查",
    "review.retryKeys": "补查 {n} 条",
    "review.failure.rate_limited": "来源限流，稍后再查",
    "review.failure.transient_access": "暂时无法访问，可稍后重试",
    "review.failure.document_limit": "文档超限，请核对原始文件",
    "review.failure.access_denied": "访问受限，请换用其他来源",
    "review.failure.quota_exhausted": "查询额度不足，请检查来源设置",
    "review.failure.source_failure": "查询失败，请检查来源记录",
    "sample.heading": "示例报告",
    "sample.local": "离线预览",
    "sample.total": "已核查 7 条引用，发现 1 组重复",
    "sample.retracted": "论文已撤稿",
    "sample.doi": "DOI 未命中",
    "sample.author": "作者不一致",
    "triage.unreviewed": "仅看未确认",
    "triage.allReviewed": "已确认全部引用。",
    "input.tooLarge": "PDF 或 ZIP 文件不能超过 50 MiB。",
    "compare.add": "新增",
    "compare.remove": "已移除",
    "compare.same": "各条目的复核等级均未变化。",
    "tasks.batch": "批量核查",
    "tasks.history": "历史任务",
    "tasks.search": "搜索文件名",
    "tasks.all": "全部任务",
    "tasks.active": "进行中",
    "tasks.refresh": "刷新",
    "tasks.choose": "选择文件",
    "tasks.start": "开始批量核查",
    "tasks.stop": "停止队列",
    "tasks.hint": "按顺序核查 ZIP、BibTeX、PDF 或文本文件。需人工确认提取结果的文件会单独列出。可以收起窗口，请保持浏览器标签页打开。",
    "tasks.empty": "没有符合条件的任务",
    "tasks.wait": "正在加载任务…",
    "tasks.done": "已处理 {n} / {total} 篇",
    "tasks.summary": "完成 {ok} · 待核对 {review} · 失败或停止 {failed}",
    "tasks.again": "重新核查此批",
    "tasks.selected": "已选 {n} 篇",
    "tasks.open": "查看",
    "tasks.delete": "删除",
    "tasks.confirm": "删除「{file}」的核查记录？此操作无法撤销，原论文文件会保留。",
    "tasks.review": "单篇核对",
    "tasks.pending": "等待中",
    "tasks.previewing": "正在提取",
    "tasks.skipped": "需核对提取",
    "tasks.noEntries": "未提取到参考文献",
    "tasks.deleted": "已删除",
    "pdf.source": "PDF 原文",
    "pdf.view": "查看原文",
    "pdf.page": "第 {n} 页",
    "pdf.close": "收起原文",
    "pdf.match": "已高亮原文",
    "pdf.miss": "未能唯一匹配，请对照摘录核对。",
    "pdf.loading": "正在渲染…",
    "pdf.excerpt": "当前会话没有原始 PDF，仅展示提取片段。",
    "pdf.error": "无法显示此页，请对照提取片段。",
    "pdf.prev": "上一页",
    "pdf.next": "下一页",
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
    "hero.title": "投稿前，核对每一条参考文献",
    "hero.subtitle":
      "对照学术数据库，找出撤稿、无效 DOI 和作者差异。逐条查看依据，导出报告或 BibTeX 补丁。",
    "hero.recommend": "推荐优先导入 Overleaf .zip 或 .bib",
    "recent.label": "最近核查",
    "input.tabFile": "上传文件",
    "input.tabPaste": "粘贴 BibTeX / 文本",
    "input.dropTitle": "拖入论文或书目文件，或点击选择",
    "input.dropHint":
      "推荐 Overleaf ZIP 或 BibTeX，支持 PDF、BBL、TeX 与 TXT",
    "arxiv.title": "在线导入 · arXiv、OpenReview 或 PDF 链接",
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
    "claim.manualLabel": "手动粘贴正文引用句（未检测到 .tex 引用上下文）",
    "claim.manualPlaceholder": "粘贴正文中引用该文献的完整句子，点击右侧按钮对照公开摘要核查…",
    "claim.manualRun": "核查所粘贴句子",
    "claim.contextHint": "已提取 {count} 处正文引用",
    "claim.noContextHint": "无 .tex 上下文（可手动粘贴句）",
    "job.followProgress": "二轮补查中 ({done}/{total})",
    "aria.brandHome": "引筛 CiteSieve 首页",
    "aria.stepper": "核查步骤",
    "aria.healthPill": "来源连通性状态",
    "aria.langToggle": "切换中英文",
    "aria.settingsOpen": "设置",
    "aria.guideOpen": "使用说明",
    "aria.errorClose": "关闭提示",
    "aria.inputModeTabs": "导入方式",
    "aria.mainTexSelect": "选择主 TeX 文件",
    "aria.arxivInput": "arXiv、OpenReview 编号或 PDF 链接",
    "aria.step2TexSelect": "切换主 TeX 文件",
    "aria.triageGrid": "幻觉风险分诊筛选",
    "aria.resultSearch": "搜索参考文献",
    "aria.statusFilter": "按核验状态筛选",
    "aria.closeEnrich": "收起补全面板",
    "aria.enrichVenueStyle": "会刊名称风格",
    "aria.closeRevision": "收起修订面板",
    "aria.closeTasks": "关闭任务窗口",
    "aria.historySearch": "按文件名搜索历史任务",
    "aria.historyFilter": "按任务状态筛选",
    "aria.closeSettings": "关闭设置",
    "aria.closeGuide": "关闭说明",
    "settings.placeholder.openalexKey": "留空则自动读取 OPENALEX_API_KEY",
    "settings.placeholder.s2Key": "留空则自动读取 SEMANTIC_SCHOLAR_API_KEY",
    "settings.placeholder.githubToken": "留空则自动读取 GITHUB_TOKEN",
    "claim.verdict.SUPPORTED": "摘要支持",
    "claim.verdict.PARTIALLY_SUPPORTED": "部分支持",
    "claim.verdict.NOT_IN_ABSTRACT": "摘要未提及",
    "claim.verdict.CONTRADICTED": "疑似与摘要冲突",
    "claim.verdict.UNVERIFIED": "无法确认",
    "claim.verdict.NO_CONTEXT": "无正文引用上下文",
    "claim.verdict.LEXICAL_MATCH": "关键词吻合",
    "claim.verdict.LOW_OVERLAP": "重合度偏低",
    "claim.verdict.NUMERIC_MISMATCH_HINT": "数值差异提示",
    "compare.summary": "较上一轮：高优先级复核 {h0}→{h1} · 重点复核 {m0}→{m1} · 已解决 {resolved} 条",
    "settings.grobidUrl": "GROBID 服务地址（可选，高精度 PDF 解析）",
    "input.pasteLabel": "直接粘贴 BibTeX 条目或参考文献纯文本",
    "input.formatLabel": "格式",
    "input.localNote": "默认在本机解析文件，联网核查会向外部数据库发送题名、DOI 等查询信息。",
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
    "action.sample": "载入示例文献",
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
    "preview.confirmExtraction": "我已对照原文核对提取结果",
    "preview.all": "全部",
    "preview.priority": "优先核对",
    "preview.duplicate": "{n} 个引用键重复，已保留所有条目。请核对正文引用。",
    "preview.unused": "已排除正文未引用的 {n} 条。",
    "preview.checkOne": "已对照原文核对 {key}",
    "preview.locators": "卷页检索",
    "preview.partial": "作者省略",
    "preview.partialHint": "原文用 et al. 省略了部分作者。请对照原文核对已列作者和卷页，匹配的候选仍需人工确认。",
    "review.checkLinks": "对照原文链接，核对发布者、资源名称和引用版本。",
    "review.nearTitle": "展开已排除的相似题名，核对署名和 DOI。",
    "review.github_repository": "查看 GitHub 仓库的引用说明，核对维护者、发布标签或提交记录。",
    "review.huggingface_model": "查看模型卡，核对发布者、模型修订版本和许可。",
    "review.huggingface_dataset": "查看数据集卡，核对发布者、数据版本和许可。",
    "review.nvd_cve": "对照 NVD 记录，核对 CVE 编号、受影响产品和版本。",
    "review.noVersion": "原文未声明版本",
    "review.revision": "链接版本 {value}",
    "review.declaredVersion": "引用版本 {value}",
    "review.submittedLinks": "原文声明链接（未核实）",
    "review.manualOnly": "未提取到可检索的题名或标识符。请对照原文核实这条引用。",
    "preview.locatorHint": "卷页检索适用于原文未列题名的引用。可直接开始核查，候选仍需人工确认。",
    "preview.priorityHint": "请先检查作者、题名和年份是否分栏正确，尤其注意一条引用包含多篇文献的情况。",
    "preview.progress": "提取已核对 {n} / {total}",
    "preview.confirmPage": "我已对照原文核对本页 {n} 条标记项",
    "preview.prev": "上一页",
    "preview.next": "下一页",
    "preview.edit": "编辑",
    "preview.close": "收起",
    "preview.checked": "已核对",
    "preview.untitled": "按卷页查",
    "preview.verifyRow": "确认提取",
    "preview.page": "第 {p} / {n} 页",
    "preview.auditAll": "核查全部 {n} 条 →",
    "preview.original": "对照原文",
    "preview.check": "待核对",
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
      "分级仅提示书目复核顺序，不能判定学术不端或正文论断是否成立。",
    "triage.empty": "当前筛选条件下暂无匹配条目。",
    "triage.ackProgress": "已人工确认 {checked} / {total}",
    "triage.retracted": "已撤稿",
    "triage.reviewed": "已人工确认",
    "triage.matchScore": "题名相似度 {score}",
    "triage.rawTrace": "原始查询轨迹与证据 ID",
    "triage.evidenceId": "证据 ID",
    "triage.releases": "发布/出版日期记录",
    "triage.followUp": "二轮补查结论",
    "triage.noTitle": "未提供标题",
    "diff.field": "字段",
    "diff.submitted": "论文提交",
    "diff.source": "数据库来源",
    "diff.state": "状态",
    "risk.high": "高优先级复核",
    "risk.medium": "重点复核",
    "risk.low": "书目瑕疵",
    "risk.unknown": "无法判断",
    "risk.none": "未见异常",
    "risk.sub.high": "撤稿、标识符无效或题名冲突",
    "risk.sub.medium": "作者或其他核心字段不一致",
    "risk.sub.low": "已有来源记录 · 细节待核对",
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
    "demo.open": "查看完整示例 →",
    "demo.note": "离线示例 · 可展开查看核查依据",
    "demo.back": "核查我的论文",
    "demo.status": "只读示例",
    "job.wait": "正在查询文献来源，完成后可导出报告。",
    "job.follow": "正在补查未解决的条目，完成后可导出报告。",
    "job.partial": "核查未完成，当前结果仅供参考，无法导出正式报告。",
    "job.coverage": "已处理 {checked} / {total} 条",
    "job.failures": "{count} 条引用有来源请求失败",
    "job.otherFailures": "部分来源请求失败",
    "job.retry": "重试受限条目",
    "job.details": "查看详情",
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
      "优先上传 Overleaf 导出的 .zip 或原始 .bib，可准确保留引用键并识别正文实际引用；也支持 .pdf 与纯文本，或点击“载入示例文献”直接体验。",
    "guide.s2Title": "2. 核对提取结果",
    "guide.s2Body":
      "对于 PDF/文本提取，可在预览表中增删条目或将断行“合并到上一行”；空必填项会以淡琥珀边框标出。",
    "guide.s3Title": "3. 按幻觉风险分诊与导出补丁",
    "guide.s3Body":
      "结果默认按“高优先级复核 → 重点复核 → 无法判断 → 书目瑕疵 → 未见异常”排序。勾选“已人工确认”追踪复核进度，最后导出单文件 HTML/Markdown 报告或格式无损的 .bib / .patch 补丁。",
    "footer.note": "零外部 CDN · 本地直连核验 · MIT License",
    "toast.settingsSaved": "设置已更新（密钥仅保留在当前页面内存）",
    "toast.copied": "已复制到剪贴板",
    "toast.sampleLoaded": "已载入 3 条示例文献，可直接核对并开始核查",
    "toast.cancelled": "已发送停止请求",
    "toast.followupStarted": "已启动未完成条目的二轮补查",
    "toast.exported": "导出完成",
    "err.noInput": "请先选择文件或粘贴参考文献文本，或点击“载入示例文献”。",
    "err.connect": "无法连接本地 CiteSieve 服务，请确认服务已启动后重试。",
    "err.noJob": "尚未生成核查任务，请先运行一次核查。",
  },
  en: {
    "review.queue": "Pending review",
    "review.scope": "Choose review scope",
    "review.all": "All",
    "review.priority": "Priority",
    "review.unresolved": "Unresolved",
    "review.minor": "Minor",
    "review.groupDone": "Group complete. Other groups still have {n} to review.",
    "review.start": "Review {n} items",
    "review.done": "All flagged references have been reviewed.",
    "review.list": "← Back to list",
    "review.position": "Review {i} of {n}",
    "review.prev": "Previous",
    "review.next": "Next",
    "review.confirm": "Confirm & continue",
    "review.last": "Confirm review",
    "review.saving": "Saving…",
    "review.reset": "Evidence changed for {n} references. Please review them again.",
    "review.retraction": "Read the retraction notice and decide whether to replace this citation.",
    "review.identifier": "Check the identifier and cited version on the publisher’s page.",
    "review.title": "Compare the titles and check that the identifier leads to the intended paper.",
    "review.author": "Check the names and order against the original author list.",
    "review.ambiguous": "Several records tied. Check the identifiers and publication versions against the original citation.",
    "review.ties": "Tied candidates",
    "review.matches": "Matching records",
    "review.matchesWhy": "Title, author order, year and conference agree",
    "review.via": "DBLP via OpenReview",
    "review.candidate": "A similar title has conflicting dates and authors. Check the DOI or original link.",
    "review.extraction": "Check the extracted title and identifiers against the original reference.",
    "review.retry": "Some lookups failed. Check the original source or retry when available.",
    "review.locator": "Open the candidate DOI and check the title and authors against the paper.",
    "locator.source": "Crossref candidate",
    "locator.candidate": "Volume, page, authors and year agree. Confirm the missing title.",
    "locator.conflict": "Check the highlighted differences against the submitted citation.",
    "locator.ambiguous": "Several candidates were found. Check the original paper.",
    "locator.empty": "No sufficiently close journal and page record was found.",
    "locator.failed": "Bibliographic lookup did not complete.",
    "locator.pending": "Needs review",
    "locator.page": "First page or article number",
    "locator.optional": "Optional for journal and page lookup",
    "locator.retained": "Lookup failed. Showing previous candidates.",
    "locator.retracted": "Possible retraction. Check the publisher’s notice.",
    "review.manual": "Check for a DOI, publisher link or another primary source.",
    "review.version": "Confirm the cited version, then check its year and publication venue.",
    "review.fields": "Compare the flagged fields with the source.",
    "review.source": "Compared with {source}",
    "review.noSource": "No matching source record yet",
    "review.doiMiss": "Neither Crossref nor DataCite returned this DOI",
    "review.affected": "Some lookups failed · {names}",
    "review.candidates": "Similar titles excluded from the match",
    "review.issues": "More verification details",
    "review.biblio": "Some bibliographic fields differ from the source.",
    "review.incomplete": "More evidence is needed. Check the original source.",
    "review.unverified": "{n} still unverified",
    "review.affectedCount": "{n} affected",
    "review.recovered": "Other evidence available or check resolved",
    "review.retryKeys": "Retry {n}",
    "review.failure.rate_limited": "Rate limited. Retry later.",
    "review.failure.transient_access": "Temporarily unavailable. Retry later.",
    "review.failure.document_limit": "Document too large. Check the original file.",
    "review.failure.access_denied": "Access restricted. Try another source.",
    "review.failure.quota_exhausted": "Quota reached. Check the source settings.",
    "review.failure.source_failure": "Lookup failed. Check the source log.",
    "sample.heading": "Sample report",
    "sample.local": "Offline preview",
    "sample.total": "7 references checked · 1 duplicate group",
    "sample.retracted": "Retracted paper",
    "sample.doi": "DOI not found",
    "sample.author": "Author mismatch",
    "triage.unreviewed": "Unreviewed only",
    "triage.allReviewed": "All references reviewed.",
    "input.tooLarge": "PDF or ZIP files cannot exceed 50 MiB.",
    "compare.add": "Added",
    "compare.remove": "Removed",
    "compare.same": "All references kept the same review level.",
    "tasks.batch": "Batch audit",
    "tasks.history": "History",
    "tasks.search": "Search filenames",
    "tasks.all": "All jobs",
    "tasks.active": "In progress",
    "tasks.refresh": "Refresh",
    "tasks.choose": "Select files",
    "tasks.start": "Start batch",
    "tasks.stop": "Stop batch",
    "tasks.hint": "Select ZIP, BibTeX, PDF or text files. Papers are checked in order. Items needing manual review are set aside. Keep this browser tab open until the queue finishes.",
    "tasks.empty": "No matching jobs",
    "tasks.wait": "Loading jobs…",
    "tasks.done": "Processed {n} / {total}",
    "tasks.summary": "{ok} completed · {review} need review · {failed} failed or stopped",
    "tasks.again": "Run batch again",
    "tasks.selected": "{n} selected",
    "tasks.open": "Open",
    "tasks.delete": "Delete",
    "tasks.confirm": "Delete the audit record for “{file}”? This cannot be undone. The original file will be kept.",
    "tasks.review": "Review separately",
    "tasks.pending": "Waiting",
    "tasks.previewing": "Extracting",
    "tasks.skipped": "Review extraction",
    "tasks.noEntries": "No references extracted",
    "tasks.deleted": "Deleted",
    "pdf.source": "PDF source",
    "pdf.view": "Show source",
    "pdf.page": "Page {n}",
    "pdf.close": "Hide source",
    "pdf.match": "Match highlighted",
    "pdf.miss": "No unique match. Compare with the excerpt.",
    "pdf.loading": "Rendering…",
    "pdf.excerpt": "Original PDF unavailable in this session. Showing extracted text.",
    "pdf.error": "Page unavailable. Check the excerpt.",
    "pdf.prev": "Previous",
    "pdf.next": "Next",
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
    "hero.title": "Check your references before submission",
    "hero.subtitle":
      "Spot retractions, invalid DOIs and author mismatches. Inspect the evidence and export a report or BibTeX patch.",
    "hero.recommend": "Overleaf .zip or .bib recommended first",
    "recent.label": "Recent Audits",
    "input.tabFile": "Upload File",
    "input.tabPaste": "Paste BibTeX / Text",
    "input.dropTitle": "Drop a paper or bibliography here, or click to browse",
    "input.dropHint":
      "Overleaf ZIP and BibTeX recommended. Also accepts PDF, BBL, TeX and TXT.",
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
    "claim.manualLabel": "Paste citing sentence (no .tex context extracted)",
    "claim.manualPlaceholder": "Paste the manuscript sentence citing this paper to compare against its public abstract…",
    "claim.manualRun": "Check Pasted Claim",
    "claim.contextHint": "{count} in-text citation(s) extracted",
    "claim.noContextHint": "No .tex context (paste sentence manually)",
    "job.followProgress": "Follow-up ({done}/{total})",
    "aria.brandHome": "CiteSieve Home",
    "aria.stepper": "Audit Steps",
    "aria.healthPill": "Source Connectivity Status",
    "aria.langToggle": "Switch Language",
    "aria.settingsOpen": "Settings",
    "aria.guideOpen": "Quick Guide",
    "aria.errorClose": "Dismiss alert",
    "aria.inputModeTabs": "Import Method",
    "aria.mainTexSelect": "Select main TeX file",
    "aria.arxivInput": "arXiv ID, OpenReview ID, or PDF URL",
    "aria.step2TexSelect": "Switch main TeX file",
    "aria.triageGrid": "Hallucination risk triage filters",
    "aria.resultSearch": "Search references",
    "aria.statusFilter": "Filter by verification status",
    "aria.closeEnrich": "Close enrich panel",
    "aria.enrichVenueStyle": "Venue name style",
    "aria.closeRevision": "Close revision panel",
    "aria.closeTasks": "Close tasks dialog",
    "aria.historySearch": "Search history by filename",
    "aria.historyFilter": "Filter jobs by status",
    "aria.closeSettings": "Close settings",
    "aria.closeGuide": "Close guide",
    "settings.placeholder.openalexKey": "Leave blank to use server OPENALEX_API_KEY",
    "settings.placeholder.s2Key": "Leave blank to use server SEMANTIC_SCHOLAR_API_KEY",
    "settings.placeholder.githubToken": "Leave blank to use server GITHUB_TOKEN",
    "claim.verdict.SUPPORTED": "Supported",
    "claim.verdict.PARTIALLY_SUPPORTED": "Partially Supported",
    "claim.verdict.NOT_IN_ABSTRACT": "Not in Abstract",
    "claim.verdict.CONTRADICTED": "Contradicted",
    "claim.verdict.UNVERIFIED": "Unverified",
    "claim.verdict.NO_CONTEXT": "No In-Text Context",
    "claim.verdict.LEXICAL_MATCH": "Lexical Match",
    "claim.verdict.LOW_OVERLAP": "Low Overlap",
    "claim.verdict.NUMERIC_MISMATCH_HINT": "Numeric Mismatch Hint",
    "compare.summary": "vs. previous: High priority {h0}→{h1} · Needs review {m0}→{m1} · {resolved} resolved",
    "settings.grobidUrl": "GROBID Server URL (Optional, High-Accuracy PDF Parsing)",
    "input.pasteLabel": "Paste BibTeX entries or plain-text references",
    "input.formatLabel": "Format",
    "input.localNote": "Files are parsed locally by default. Online checks send queries such as titles and DOIs to external registries.",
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
    "action.sample": "Load sample entries",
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
    "preview.confirmExtraction": "I checked the extraction against the original document",
    "preview.all": "All",
    "preview.priority": "Check first",
    "preview.duplicate": "Repeated keys ({n}). All records retained. Check citations in the text.",
    "preview.unused": "Uncited entries excluded from this list ({n}).",
    "preview.checkOne": "Checked {key} against the original",
    "preview.locators": "Journal lookup",
    "preview.partial": "Partial authors",
    "preview.partialHint": "The citation uses et al. Check the listed authors, volume and pages. Confirm candidates manually.",
    "review.checkLinks": "Check the publisher, resource name and cited version using the submitted links.",
    "review.nearTitle": "Compare the authors and DOI of the excluded title below.",
    "review.github_repository": "Check the GitHub citation file, maintainers, release tag or commit.",
    "review.huggingface_model": "Check the model card for its publisher, revision and license.",
    "review.huggingface_dataset": "Check the dataset card for its publisher, revision and license.",
    "review.nvd_cve": "Compare the CVE ID, affected product and versions with the NVD record.",
    "review.noVersion": "No version specified",
    "review.revision": "Revision in link {value}",
    "review.declaredVersion": "Cited version {value}",
    "review.submittedLinks": "Links supplied in the citation (unverified)",
    "review.manualOnly": "No searchable title or identifier was extracted. Check the original citation manually.",
    "preview.locatorHint": "For citations without titles, search by journal, volume, page and author. Confirm any candidates manually.",
    "preview.priorityHint": "Check the author, title and year fields, especially where a single entry cites multiple papers.",
    "preview.progress": "Extraction checked {n} / {total}",
    "preview.confirmPage": "I checked the {n} flagged entries on this page",
    "preview.prev": "Previous",
    "preview.next": "Next",
    "preview.edit": "Edit",
    "preview.close": "Collapse",
    "preview.checked": "Checked",
    "preview.untitled": "Journal lookup",
    "preview.verifyRow": "Confirm fields",
    "preview.page": "Page {p} of {n}",
    "preview.auditAll": "Check all {n} →",
    "preview.original": "Original citation",
    "preview.check": "Check extraction",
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
    "triage.matchScore": "Title similarity {score}",
    "triage.rawTrace": "Raw Query Trace & Evidence ID",
    "triage.evidenceId": "Evidence ID",
    "triage.releases": "Release / Publication Dates",
    "triage.followUp": "Follow-up Outcome",
    "triage.noTitle": "No title provided",
    "diff.field": "Field",
    "diff.submitted": "Submitted",
    "diff.source": "Source",
    "diff.state": "State",
    "risk.high": "High priority",
    "risk.medium": "Needs review",
    "risk.low": "Minor issues",
    "risk.unknown": "Inconclusive",
    "risk.none": "No issues found",
    "risk.sub.high": "Retraction, invalid ID or title conflict",
    "risk.sub.medium": "Suspicious author or metadata mismatch",
    "risk.sub.low": "Source found · Check details",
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
    "demo.open": "View full sample →",
    "demo.note": "Offline sample · Evidence recorded in Chinese",
    "demo.back": "Check my paper",
    "demo.status": "Read-only sample",
    "job.wait": "Looking up references. Export will be available when the audit finishes.",
    "job.follow": "Checking unresolved references again. Export will be available when finished.",
    "job.partial": "Audit incomplete. These partial results cannot be exported.",
    "job.coverage": "Processed {checked} / {total}",
    "job.failures": "Source requests failed for {count} references",
    "job.otherFailures": "Some source requests failed",
    "job.retry": "Retry affected references",
    "job.details": "See details",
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
      "Upload an Overleaf .zip or raw .bib for exact keys and cited-only coverage, or import .pdf / plain text, or click Load sample entries.",
    "guide.s2Title": "2. Review Extracted Entries",
    "guide.s2Body":
      "Add, delete, or merge broken PDF rows in the preview table. Missing required fields are highlighted in soft amber.",
    "guide.s3Title": "3. Triage by Hallucination Risk & Export Patches",
    "guide.s3Body":
      "Entries sort by High priority → Needs review → Inconclusive → Minor issues → No issues found. Track manual sign-off and export self-contained HTML/MD reports or format-preserving .bib / .patch files.",
    "footer.note": "Zero external CDN · Local Direct Audit · MIT License",
    "toast.settingsSaved": "Settings saved (keys stay in current page memory only)",
    "toast.copied": "Copied to clipboard",
    "toast.sampleLoaded": "Loaded 3 sample references — ready to review and audit",
    "toast.cancelled": "Cancellation requested",
    "toast.followupStarted": "Follow-up verification started for incomplete entries",
    "toast.exported": "Export downloaded",
    "err.noInput": "Select a file, paste references, or click Load sample entries first.",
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

function affectedKeys(report, { retryable = false } = {}) {
  const known = new Set((report?.references || []).map((ref) => ref.key));
  return [...new Set(normalizeSourceFailures(report?.source_failures)
    .filter((failure) => failure && failure.unresolved !== false && known.has(failure.key) &&
      (!retryable || failure.potentially_retryable !== false))
    .map((failure) => failure.key))];
}

function isRetractedReference(ref) {
  return Boolean(ref && (ref.retracted === true || ref.api_data?.retracted === true ||
    ref.issue_details?.some((issue) => issue?.code === "RETRACTED")));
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
  const titleParts = [ref.bib_title, orig.title, api.title, locatorLabel(ref),
    ...(ref.locator_lookup?.records || []).flatMap((r) => [r.title, r.doi, r.first_page])];
  const leads = reviewTools.submittedLinks(ref).flatMap(({ url, resource }) =>
    [url, resource?.identifier, resource?.revision, resource?.declared_version]);
  const candidates = reviewTools.rejectedCandidates(ref).flatMap(r => [r.title, r.year, r.doi, r.authors]);
  return [ref.key, orig.url, ref.raw_reference, ...leads, ...candidates, ...titleParts, ...authors, ...doiParts, ...arxivParts, ...yearParts]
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

// Highlight changed text only. Verification and risk decisions remain server-side.
function fieldDifference(row) {
  const values = [row.inputValue, row.sourceValue];
  const unchanged = values.map((value) => [value, "", ""]);
  if (!["mismatch", "needs_review"].includes(row.state)
      || !["authors", "title", "doi", "year"].includes(row.field)) return unchanged;
  // Keep the original whitespace and punctuation when slicing. Han characters
  // are separate tokens, so a single changed negation remains visible.
  const tokens = values.map((value) => Array.from(value.matchAll(
    /\p{Script=Han}|(?:(?!\p{Script=Han})[\p{L}\p{M}\p{N}])+|\S/gu
  )));
  const [a, b] = tokens;
  if (!a.length || !b.length) return unchanged;
  const equal = (x, y) => x[0].toLowerCase() === y[0].toLowerCase();
  let start = 0;
  let end = 0;
  const limit = Math.min(a.length, b.length);
  while (start < limit && equal(a[start], b[start])) start++;
  while (end < limit - start && equal(a[a.length-1-end], b[b.length-1-end])) end++;
  if (!start && !end) return unchanged;
  return tokens.map((list, i) => {
    if (start + end === list.length) return unchanged[i];
    let left = start;
    let right = list.length - 1 - end;
    if (row.field === "authors") {
      const separator = /^(?:and|、|,|，|&|;|；)$/i;
      while (left < right && separator.test(list[left][0])) left++;
      while (right > left && separator.test(list[right][0])) right--;
    }
    const first = list[left].index;
    const last = list[right];
    const until = last.index + last[0].length;
    return [values[i].slice(0, first), values[i].slice(first, until), values[i].slice(until)];
  });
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
      inputValue: key === "retraction" && check.input_value === false && !Object.hasOwn(orig, "retracted")
        ? emptyMarker : formatCheckValue(key, check.input_value, lang),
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
    if (parsed.username || parsed.password) return "";
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    return "";
  }
  return "";
}

function locatorLabel(ref) {
  if (!ref?.locator_lookup) return "";
  const fields = ref.resolved_fields || ref.original_fields || {};
  return [[fields.journal, fields.volume].filter(Boolean).join(" "), fields.pages,
    fields.year].filter(Boolean).join(" · ");
}

function buildScholarUrl(ref) {
  const title = String(ref?.bib_title || ref?.original_fields?.title || ref?.api_data?.title || locatorLabel(ref)).trim();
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

const PREVIEW_PAGE_SIZE = 25;

function previewGroup(entry) {
  if (!entry._extraction_review) return "other";
  if (entry._authors_truncated === true) return "partial";
  return entry._locator_ready === true ? "locators" : "flagged";
}

function previewWindow(entries, group, page) {
  const groups = { all: [], flagged: [], partial: [], locators: [] };
  entries.forEach((entry, idx) => {
    groups.all.push(idx);
    groups[previewGroup(entry)]?.push(idx);
  });
  if (!groups[group]?.length) group = "all";
  const indices = groups[group];
  const pages = Math.max(1, Math.ceil(indices.length / PREVIEW_PAGE_SIZE));
  page = Math.max(0, Math.min(page, pages - 1));
  const start = page * PREVIEW_PAGE_SIZE;
  return { groups, group, page, pages, indices: indices.slice(start, start + PREVIEW_PAGE_SIZE) };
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

  delete prev._locator_ready;
  prev.title = concatField(prev.title, curr.title, " ");
  prev.author = concatField(prev.author, curr.author, " and ");
  if (!String(prev.year || "").trim() && String(curr.year || "").trim()) prev.year = curr.year;
  if (!String(prev.doi || "").trim() && String(curr.doi || "").trim()) prev.doi = curr.doi;
  if (!String(prev.eprint || "").trim() && String(curr.eprint || "").trim()) prev.eprint = curr.eprint;
  if (!String(prev.url || "").trim() && String(curr.url || "").trim()) prev.url = curr.url;

  if (curr._raw_reference) prev._raw_reference = concatField(prev._raw_reference, curr._raw_reference, "\n");
  if (curr._extraction_review) prev._extraction_review = true;
  if (prev._declared_fields) {
    prev._declared_fields = { ...prev._declared_fields };
    for (const field of ["title", "author", "year", "doi", "eprint", "url"]) {
      if (prev[field] !== entries[index - 1][field]) prev._declared_fields[field] = prev[field];
    }
  }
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
    volume: orig.volume || "",
    pages: orig.pages || "",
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
  const entry = Object.hasOwn(ackMap, ref.key) ? ackMap[ref.key] : undefined;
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
    if (v === "PARTIALLY_SUPPORTED" || v === "LOW_OVERLAP" || v === "NUMERIC_MISMATCH_HINT") return "partial";
    if (v === "CONTRADICTED") return "contradicted";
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
    checkedEntries: new WeakSet(),
    editedEntries: new WeakSet(),
    previewGroup: "all",
    previewPage: 0,
    previewIndices: [],
    recentJobs: [],
    jobId: null,
    job: null,
    acknowledgements: {},
    savingAcks: new Set(),
    reviewKey: null,
    reviewScope: "all",
    jobGeneration: 0,
    riskFilter: "all",
    statusFilter: "ALL",
    searchQuery: "",
    collapsePreprintDrift: false,
    expandedKeys: new Set(),
    investigations: new Map(),
    claimChecks: new Map(),
    manualClaimTexts: new Map(),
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

  async function apiJson(path, { method = "GET", body = null, allowNotModified = false } = {}) {
    const hasBody = body !== null && body !== undefined;
    const needsToken = method !== "GET" || path.startsWith("/api/jobs");
    // A fast click after reload can precede the bootstrap response.
    if (needsToken && !state.token) {
      await bootstrapReady;
      if (!state.token) throw new Error(t("err.connect"));
    }
    const headers = buildRequestHeaders(needsToken ? state.token : "", { json: hasBody });
    const response = await fetch(path, {
      method,
      headers,
      body: hasBody ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
    if (allowNotModified && response.status === 304) {
      return null;
    }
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
    for (const node of document.querySelectorAll("[data-i18n-aria]")) {
      const key = node.getAttribute("data-i18n-aria");
      if (key) node.setAttribute("aria-label", t(key));
    }
    for (const node of document.querySelectorAll("[data-i18n-placeholder]")) {
      const key = node.getAttribute("data-i18n-placeholder");
      if (key) node.placeholder = t(key);
    }
    $("result-search").placeholder = t("input.searchPlaceholder");
    $("arxiv-id-input").placeholder = t("arxiv.placeholder");
    $("lang-toggle").textContent = state.lang === "zh" ? "中 / EN" : "EN / 中";

    updateHealthPill();
    if (state.preview) renderPreviewStep();
    if (state.job) renderTriageStep();
    renderRecentJobs();
    $("history-search").placeholder = t("tasks.search");
    pdfViewer.refresh();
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
      if (isBinary && file.size > 50 * 1024 * 1024) {
        reject(new Error(t("input.tooLarge")));
        return;
      }
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Failed to read file"));
      if (isBinary) {
        reader.onload = () => resolve({
          filename: file.name,
          content_base64: reader.result.slice(reader.result.indexOf(",") + 1),
          format: lower.endsWith(".zip") ? "zip" : "pdf",
        });
        reader.readAsDataURL(file);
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

  function applyPreviewResponse(data, overrideMainTex = "", pdfFile = null) {
    state.previewJobId = null;
    state.previewPdf = pdfFile;
    state.preview = data;
    state.entries = Array.isArray(data.entries) ? data.entries.map((e) => ({ ...e })) : [];
    state.diagnostics = Array.isArray(data.diagnostics) ? data.diagnostics : [];
    state.rawBib = data.raw_bib ?? null;
    state.sourceKind = String(data.source_kind || "");
    state.citationContexts =
      data.citation_contexts && typeof data.citation_contexts === "object" ? data.citation_contexts : {};
    state.texFiles = Array.isArray(data.tex_files) ? data.tex_files : [];
    state.selectedMain = data.selected_main || "";
    state.previewGroup = "all";
    state.previewPage = 0;
    state.checkedEntries = new WeakSet();
    state.editedEntries = new WeakSet();
    if (data.extraction_review_required && !state.entries.some(e => e._extraction_review)) {
      for (const entry of state.entries) entry._extraction_review = true;
    }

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
    const file = state.inputMode === "file" ? state.file : null;
    let payload = null;
    if (state.inputMode === "file") {
      if (!state.file && !state.filePayload) {
        showError(t("err.noInput"), { showSettings: false });
        return;
      }
      try {
        payload = state.filePayload || (await readFilePayload(state.file));
      } catch (err) {
        showError(err.message, { showSettings: false });
        return;
      }
      if (state.file !== file) return;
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
      if (file && state.file !== file) return;
      applyPreviewResponse(data, overrideMainTex, payload.format === "pdf" ? file : null);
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
    const flagged = state.entries.filter(entry => entry._extraction_review);
    const visible = state.previewIndices.map(i => state.entries[i]).filter(entry => entry._extraction_review);
    if (typeof checked === "boolean") {
      for (const entry of visible) {
        if (checked) state.checkedEntries.add(entry);
        else state.checkedEntries.delete(entry);
      }
    }
    const count = visible.filter(e => state.checkedEntries.has(e)).length;
    for (const position of ["top", "bottom"]) {
      const box = $("confirm-extraction-" + position);
      box.parentElement.hidden = !visible.length;
      box.checked = count > 0 && count === visible.length;
      box.indeterminate = count > 0 && count < visible.length;
      box.nextElementSibling.textContent = t("preview.confirmPage", { n: visible.length });
    }
    $("preview-progress").textContent = flagged.length ? t("preview.progress", {
      n: flagged.filter(e => state.checkedEntries.has(e)).length, total: flagged.length,
    }) : "";
    for (const row of $("preview-tbody").rows) {
      const entry = state.entries[row.dataset.rowIndex];
      const checkbox = row.querySelector(".check-extraction");
      if (checkbox) {
        checkbox.checked = state.checkedEntries.has(entry);
        checkbox.setAttribute("aria-label", t("preview.checkOne", { key: entry.ID }));
      }
      const badge = row.querySelector(".extract-flag");
      if (!badge) continue;
      const done = state.checkedEntries.has(entry);
      badge.classList.toggle("is-checked", done);
      badge.textContent = t(done ? "preview.checked" : state.previewGroup === "locators" ? "preview.verifyRow" :
        previewGroup(entry) === "partial" ? "preview.partial" :
        previewGroup(entry) === "locators" ? "preview.untitled" : "preview.check");
    }
  }

  function extractionBadge(entry) {
    return el("label", { className: "entry-confirm" }, [
      el("input", {
        type: "checkbox", className: "check-extraction",
        onChange: (ev) => {
          if (ev.target.checked) state.checkedEntries.add(entry);
          else state.checkedEntries.delete(entry);
          syncExtractionConfirmation();
        },
      }),
      el("span", { className: "extract-flag" }),
    ]);
  }

  function showPreviewPage(page, group = state.previewGroup) {
    state.previewGroup = group;
    state.previewPage = page;
    renderPreviewStep();
    const anchor = $("preview-scope").hidden ? $("step-2-heading") : $("preview-scope");
    anchor.scrollIntoView({ block: "start" });
  }

  function renderPreviewNavigation(view) {
    const { groups, group, page, pages } = view;
    $("preview-scope").hidden = !groups.locators.length && !groups.partial.length &&
      (!groups.flagged.length || groups.flagged.length === groups.all.length) && pages === 1;
    for (const [key, label] of [["all", "all"], ["flagged", "priority"], ["partial", "partial"], ["locators", "locators"]]) {
      const button = $("preview-" + key);
      button.hidden = !groups[key].length || (key === "flagged" && groups[key].length === groups.all.length);
      button.setAttribute("aria-pressed", String(key === group));
      button.textContent = t("preview." + label) + " · " + groups[key].length;
    }
    const hint = $("preview-hint");
    hint.hidden = group === "all" && !groups.locators.length;
    hint.textContent = t(group === "partial" ? "preview.partialHint" : group === "flagged" ? "preview.priorityHint" : "preview.locatorHint");
    for (const position of ["top", "bottom"]) {
      const nav = $("preview-pages-" + position);
      nav.hidden = pages === 1;
      const button = (label, delta, disabled) => el("button", {
        type: "button", className: "btn btn-secondary btn-xs", disabled,
        textContent: t("preview." + label), onClick: () => showPreviewPage(page + delta),
      });
      nav.replaceChildren(button("prev", -1, page === 0),
        el("span", { textContent: t("preview.page", { p: page + 1, n: pages }) }),
        button("next", 1, page === pages - 1));
      $("start-audit-" + position).textContent = auditButtonLabel();
    }
  }

  function updateRequiredStyle(input) {
    const empty = !String(input.value || "").trim();
    input.classList.toggle("field-missing-required", empty);
  }

  function auditButtonLabel() {
    return state.previewGroup !== "all" || state.entries.length > PREVIEW_PAGE_SIZE ? t("preview.auditAll", { n: state.entries.length }) : t("action.startAudit");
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
    const duplicates = state.diagnostics.filter(d => d.code === "DUPLICATE_BBL_KEY");
    const other = state.diagnostics.filter(d => d.code !== "DUPLICATE_BBL_KEY");
    diagBox.hidden = !state.diagnostics.length;
    const expanded = diagBox.querySelector("details")?.open;
    diagBox.replaceChildren();
    if (duplicates.length) {
      diagBox.append(el("details", { open: expanded }, [
        el("summary", { textContent: t("preview.duplicate", { n: duplicates.length }) }),
        el("ul", {}, duplicates.map(d => el("li", { textContent: sanitizeDisplayText(d.message) }))),
      ]));
    }
    if (other.length) {
      if (!duplicates.length) diagBox.append(el("strong", { textContent: t("details.diagnostics") }));
      diagBox.append(el("ul", {}, other.map(d => el("li", {
        textContent: d.code === "UNUSED_ENTRIES" && d.count ? t("preview.unused", { n: d.count }) :
          sanitizeDisplayText(typeof d === "string" ? d : d.message || d.code || ""),
      }))));
    }

    const tbody = $("preview-tbody");
    tbody.replaceChildren();
    const view = previewWindow(state.entries, state.previewGroup, state.previewPage);
    state.previewGroup = view.group;
    state.previewPage = view.page;
    state.previewIndices = view.indices;
    renderPreviewNavigation(view);
    const compact = view.group === "locators" || view.group === "partial";
    $("preview-table").classList.toggle("compact-locators", compact);

    for (const idx of view.indices) {
      const entry = state.entries[idx];
      const byPage = entry._locator_ready || (!entry.title && entry.journal && entry.volume && entry.pages);
      const makeFieldInput = (field, labelKey, required = false, placeholder = "") => {
        const val = entry[field] ?? "";
        const multiline = field === "author" || field === "title";
        const input = el(multiline ? "textarea" : "input", {
          ...(multiline ? { rows: 2 } : { type: "text", value: String(val) }),
          className: `preview-input${required && !String(val).trim() ? " field-missing-required" : ""}`,
          placeholder,
          "aria-label": `${t(labelKey)} #${idx + 1}`,
          onInput: (ev) => {
            state.entries[idx][field] = ev.target.value;
            state.editedEntries.add(entry);
            const wasChecked = state.checkedEntries.delete(entry);
            if (wasChecked || field === "ID") syncExtractionConfirmation();
            if (entry._declared_fields) {
              entry._declared_fields = { ...entry._declared_fields, [field]: ev.target.value };
            }
            if (required) updateRequiredStyle(ev.target);
          },
        });
        if (multiline) {
          input.value = String(val);
          const resize = () => {
            input.style.height = "auto";
            input.style.height = input.scrollHeight + 2 + "px";
          };
          input.addEventListener("focus", resize);
          input.addEventListener("input", resize);
          input.addEventListener("blur", () => input.style.removeProperty("height"));
        }
        return el("div", { className: "cell-input-group" }, [
          el("label", { className: "field-micro-label", textContent: t(labelKey) }),
          input,
        ]);
      };

      const mergeBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("preview.mergePrev"),
        disabled: !view.indices.includes(idx - 1),
        onClick: () => {
          const merged = mergePreviewRows(state.entries, idx)[idx - 1];
          state.entries.splice(idx - 1, 2, merged);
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
        el("td", {}, [
          makeFieldInput("ID", "field.key", false, `ref_${idx + 1}`),
          entry._extraction_review && !compact ? extractionBadge(entry) : null,
        ]),
        el("td", {}, [
          makeFieldInput("title", "field.title", !byPage, t(byPage ? "locator.optional" : "field.title")),
          byPage ? el("div", { className: "locator-inputs" }, [
            makeFieldInput("journal", "field.journal"),
            makeFieldInput("volume", "field.volume"),
            makeFieldInput("pages", "locator.page"),
          ]) : null,
          entry._raw_reference ? el("details", { className: "extract-original", open: view.group === "flagged" }, [
            el("summary", { textContent: t("preview.original") }),
            el("p", { textContent: entry._raw_reference }),
          ]) : null,
        ]),
        el("td", {}, [makeFieldInput("author", "field.author", true, t("field.author"))]),
        el("td", {}, [makeFieldInput("year", "field.year", true, t("field.year"))]),
        el("td", {}, [
          makeFieldInput("doi", "field.doi", false, "10.xxxx/..."),
          makeFieldInput("eprint", "field.arxiv", false, "2301.00001"),
          makeFieldInput("url", "field.url", false, "https://..."),
        ]),
        el("td", {}, [el("div", { className: "row-action-stack" }, [mergeBtn, deleteBtn])]),
      ]);
      if (compact) {
        const toggle = el("button", {
          type: "button", className: "btn btn-secondary btn-xs", "aria-expanded": "false",
          textContent: t("preview.edit"),
          onClick: () => {
            tr.hidden = !tr.hidden;
            toggle.setAttribute("aria-expanded", String(!tr.hidden));
            toggle.textContent = t(tr.hidden ? "preview.edit" : "preview.close");
            if (tr.hidden) {
              key.textContent = entry.ID;
              refresh();
            }
          },
        });
        const key = el("code", { textContent: entry.ID });
        const values = el("div", { className: "locator-preview-values" });
        const refresh = () => values.replaceChildren(
          el("strong", { textContent: [entry.journal, entry.volume, entry.pages, entry.year].join(" · ") }),
          el("span", { textContent: entry.author }),
          ...[entry.title, entry.doi, entry.eprint, entry.url].filter(Boolean).map(textContent => el("span", { textContent })),
        );
        refresh();
        tr.hidden = true;
        tbody.append(el("tr", { className: "locator-preview", dataset: { rowIndex: idx } }, [
          el("td", { colspan: "6" }, [
            el("div", { className: "locator-summary" }, [
              el("div", {}, [key, extractionBadge(entry)]),
              values,
              el("div", { className: "locator-original" }, [
                el("b", { textContent: t("preview.original") }),
                el("span", { textContent: entry._raw_reference }),
              ]),
              toggle,
            ]),
          ]),
        ]));
      }
      tbody.append(tr);
    }
    syncExtractionConfirmation();
  }

  function addPreviewRow() {
    state.previewGroup = "all";
    state.previewPage = Math.floor(state.entries.length / PREVIEW_PAGE_SIZE);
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
      if (state.checkedEntries.has(entry)) copy._extraction_review = false;
      if (state.editedEntries.has(entry)) {
        delete copy._locator_ready;
        if (!/\band\s+others\s*$/i.test(copy.author || "")) delete copy._authors_truncated;
      }
      return copy;
    });

    const pdfFile = state.previewPdf;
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
      const snapshot = resp.job || {
        id: resp.id,
        status: resp.status || "running",
        filename: payload.filename,
        progress: { checked: 0, total: entries.length, phase: "initial" },
        report: null,
        acknowledgements: {},
      };
      state.previewJobId = snapshot.id;
      if (pdfFile) jobPdfs.set(snapshot.id, pdfFile);
      displayJob(snapshot);
      pollJob(state.jobId);
    } catch (err) {
      state.busy = false;
      showError(err.message, { showSettings: true, retryFn: startAudit });
    } finally {
      topBtn.disabled = false;
      bottomBtn.disabled = false;
      topBtn.textContent = auditButtonLabel();
      bottomBtn.textContent = auditButtonLabel();
    }
  }

  async function pollJob(jobId, failures = 0) {
    clearTimeout(state.pollTimer);
    if (!jobId || state.jobId !== jobId) return;
    try {
      const knownVersion =
        state.job && state.job.id === jobId && Number.isInteger(state.job.version) && state.job.version > 0
          ? state.job.version
          : null;
      const pollUrl = knownVersion !== null
        ? `/api/jobs/${encodeURIComponent(jobId)}?since_version=${knownVersion}`
        : `/api/jobs/${encodeURIComponent(jobId)}`;
      const snapshot = await apiJson(pollUrl, { allowNotModified: true });
      if (state.jobId !== jobId) return;
      if (snapshot === null) {
        if (state.job?.status === "queued" || state.job?.status === "running") {
          state.busy = true;
          state.pollTimer = setTimeout(() => pollJob(jobId, 0), 900);
        }
        return;
      }
      const changed = Object.keys(state.acknowledgements).filter((key) =>
        state.acknowledgements[key]?.acknowledged && snapshot.acknowledgements?.[key]?.acknowledged === false);
      if (changed.length) toast(t("review.reset", { n: changed.length }));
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

  function displayJob(snapshot) {
    state.reviewKey = null;
    state.reviewScope = "all";
    state.jobGeneration++;
    state.savingAcks = new Set();
    pdfViewer.close();
    clearTimeout(state.pollTimer);
    state.compareCache.clear();
    state.jobId = snapshot.id;
    state.job = snapshot;
    state.collapsePreprintDrift = false;
    $("collapse-preprint-drift").checked = false;
    $("unreviewed-only").checked = false;
    $("run-details-drawer").open = false;
    $("export-menu").open = false;
    $("rerun-menu").open = false;
    state.acknowledgements = { ...(snapshot.acknowledgements || {}) };
    state.riskFilter = "all";
    state.statusFilter = "ALL";
    state.searchQuery = "";
    $("result-search").value = "";
    $("status-filter").value = "ALL";
    state.expandedKeys.clear();
    state.investigations.clear();
    state.claimChecks.clear();
    state.manualClaimTexts.clear();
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
  }

  async function openRecentJob(jobId, demo = false, focusKey = null) {
    clearError();
    try {
      const snapshot = await apiJson(demo ? "/demo.json" : `/api/jobs/${encodeURIComponent(jobId)}`);
      if (!snapshot.id || !snapshot.status) throw new Error(t("err.connect"));
      if (demo) snapshot.isDemo = true;
      displayJob(snapshot);
      if (focusKey) {
        state.expandedKeys.add(focusKey);
        renderReferencesList(snapshot.report.references);
        const target = Array.from($("references-list").children).find((card) => card.dataset.key === focusKey);
        target?.scrollIntoView({ block: "start", behavior: "instant" });
        target?.querySelector(".ref-card-actions button")?.focus({ preventScroll: true });
      }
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
    const hasFollowUpCounts =
      progress.phase === "follow_up" &&
      Number.isInteger(progress.follow_up_total) &&
      progress.follow_up_total > 0;
    if (job.status === "running") {
      statusPill.textContent = hasFollowUpCounts
        ? t("job.followProgress", {
            done: progress.follow_up_done ?? 0,
            total: progress.follow_up_total,
          })
        : t("job.running", {
            checked: progress.checked ?? refs.length,
            total: progress.total ?? refs.length,
          });
    } else {
      statusPill.textContent = t(`job.${job.status}`) || job.status;
    }
    $("cancel-job-btn").hidden = !isRunning;
    const demo = Boolean(job.isDemo);
    const complete = job.status === "completed";
    const canExport = complete && !demo;
    if (demo) statusPill.textContent = t("demo.status");
    $("demo-back").hidden = !demo;
    $("rerun-continue-btn").hidden = !refs.length;
    for (const id of ["export-html-btn", "export-md-btn", "export-menu", "toggle-enrich-btn", "toggle-revision-btn", "rerun-revise-btn"]) {
      $(id).hidden = !canExport;
    }
    $("rerun-edit-btn").hidden = !state.preview || state.previewJobId !== job.id;
    $("ack-progress").hidden = demo || !refs.length;
    $("unreviewed-control").hidden = demo;
    const groups = pendingGroups(refs);
    if (!complete || !groups[state.reviewScope].some((ref) => ref.key === state.reviewKey)) {
      state.reviewKey = null;
      state.reviewScope = "all";
    }
    const queue = groups[state.reviewScope];
    const reviewing = Boolean(state.reviewKey);
    $("job-actions").hidden = reviewing || demo || isRunning || (!complete && !refs.length && state.previewJobId !== job.id);
    $("review-start").hidden = !complete || !queue.length || reviewing;
    $("review-start").textContent = t("review.start", { n: queue.length });
    $("review-start").disabled = state.savingAcks.size > 0;
    $("audit-summary").hidden = reviewing;
    $("review-exit").disabled = state.savingAcks.size > 0;
    $("review-controls").hidden = !reviewing;
    $("step-3-panel").classList.toggle("is-reviewing", reviewing);
    $("review-queue").hidden = !reviewing;
    $("queue-items").replaceChildren();
    $("run-details-drawer").hidden = reviewing;
    $("triage-grid").hidden = !refs.length || reviewing;
    $("result-toolbar").hidden = !refs.length || reviewing;
    if (reviewing) {
      const i = queue.findIndex((ref) => ref.key === state.reviewKey);
      const busy = state.savingAcks.size > 0;
      const selector = $("review-groups");
      selector.setAttribute("aria-label", t("review.scope"));
      selector.hidden = Object.values(groups).filter((items) => items.length).length <= 2
        && state.reviewScope === "all";
      selector.replaceChildren(...Object.entries(groups).filter(([, items]) => items.length)
        .map(([name, items]) => el("button", {
          type: "button", dataset: { scope: name }, disabled: busy,
          "aria-pressed": String(name === state.reviewScope),
          onClick: () => {
            const keep = items.find((item) => item.key === state.reviewKey);
            state.reviewScope = name;
            setReviewKey((keep || items[0]).key);
          },
        }, [t("review." + name), el("span", { textContent: items.length })])));
      for (const ref of queue) {
        const level = normalizeRiskLevel(ref);
        const title = ref.bib_title || ref.original_fields?.title || locatorLabel(ref) || ref.key;
        const active = ref.key === state.reviewKey;
        const button = el("button", {
          type: "button", title, className: "queue-item", disabled: busy,
          "aria-current": active ? "step" : "false",
          onClick: () => setReviewKey(ref.key),
        }, [
          el("span", { className: "queue-meta" }, [
            el("span", { className: "risk-badge risk-" + level, textContent: t("risk." + level) }),
            el("code", { textContent: ref.key }),
          ]),
          el("span", { className: "queue-title", textContent: title }),
        ]);
        $("queue-items").append(button);
      }
      const nav = $("queue-items");
      const current = nav.children[i];
      if (current) nav.scrollTop = current.offsetTop - nav.clientHeight / 2 + current.offsetHeight / 2;
      $("review-position").textContent = t("review.position", { i: i + 1, n: queue.length });
      $("review-prev").disabled = busy || i <= 0;
      $("review-next").disabled = busy || i === queue.length - 1;
      $("review-confirm").hidden = demo;
      $("review-confirm").disabled = busy;
      $("review-confirm").textContent = t(busy ? "review.saving" : queue.length > 1 ? "review.confirm" : "review.last");
    }
    $("coverage-summary").textContent = t("job.coverage", {
      checked: progress.checked ?? refs.length,
      total: progress.total ?? refs.length,
    });
    $("audit-note").textContent = demo ? t("demo.note")
      : isRunning
        ? hasFollowUpCounts
          ? t("job.followProgress", {
              done: progress.follow_up_done ?? 0,
              total: progress.follow_up_total,
            })
          : t(progress.phase === "follow_up" ? "job.follow" : "job.wait")
      : complete ? "" : t("job.partial");
    $("audit-progress").hidden = !isRunning;
    if (isRunning && hasFollowUpCounts) {
      $("audit-progress").value = 100 * (progress.follow_up_done || 0) / progress.follow_up_total;
    } else if (isRunning && progress.total && progress.phase !== "follow_up") {
      $("audit-progress").value = 100 * (progress.checked || 0) / progress.total;
    } else {
      $("audit-progress").removeAttribute("value");
    }
    const affected = affectedKeys(report);
    const retryable = affectedKeys(report, { retryable: true });
    const unverified = refs.filter((r) => r.status === "UNVERIFIED" && affected.includes(r.key)).length;
    $("source-warning").hidden = !normalizeSourceFailures(report.source_failures).some((f) => f.unresolved !== false);
    $("source-summary").textContent = affected.length ? t("job.failures", { count: affected.length }) : t("job.otherFailures");
    if (unverified) $("source-summary").textContent += " · " + t("review.unverified", { n: unverified });
    $("retry-affected").hidden = !canExport || !retryable.length;
    $("retry-affected").textContent = t("review.retryKeys", { n: retryable.length });
    if (!canExport) {
      state.revisionOpen = state.enrichOpen = false;
      $("revision-drawer").hidden = $("enrich-drawer").hidden = true;
    }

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
    if (convKey && complete) {
      const cachedComp = state.compareCache.get(convKey);
      if (cachedComp) {
        convShort = formatConvergenceSummary(cachedComp, state.lang);
        if (convShort) {
          $("compare-head").textContent = convShort;
          const rows = $("compare-rows");
          rows.replaceChildren();
          for (const change of cachedComp.changes || []) {
            const badge = (level, fallback) => el("span", {
              className: "risk-badge risk-" + (level || "unknown"),
              textContent: t(level ? "risk." + level : fallback),
            });
            rows.append(el("div", { className: "compare-row" }, [
              el("code", { textContent: change.key }),
              badge(change.before, "compare.add"), el("span", { textContent: "→" }),
              badge(change.after, "compare.remove"),
            ]));
          }
          if (!rows.childElementCount) rows.textContent = t("compare.same");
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
    const pct = hasFollowUpCounts
      ? Math.min(100, Math.round(((progress.follow_up_done || 0) / progress.follow_up_total) * 100))
      : progress.total
        ? Math.min(100, Math.round(((progress.checked || 0) / progress.total) * 100))
        : isRunning ? 10 : 100;
    $("run-phase-label").textContent = progress.phase || job.status || "";
    $("run-progress-count").textContent = hasFollowUpCounts
      ? `${progress.follow_up_done ?? 0} / ${progress.follow_up_total}`
      : `${progress.checked ?? refs.length} / ${progress.total ?? refs.length}`;
    $("run-progress-fill").value = pct;

    const diagnosticsList = Array.isArray(report.diagnostics) ? report.diagnostics : [];
    const sourceFailuresList = normalizeSourceFailures(report.source_failures);
    const diagCount = diagnosticsList.length;
    const failCount = sourceFailuresList.length;
    $("run-details-meta").textContent = [
      `${progress.checked ?? refs.length}/${progress.total ?? refs.length}`,
      `${t("details.diagnostics")}: ${diagCount}`,
      `${t("details.failures")}: ${failCount}`,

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
      for (const group of reviewTools.groupFailures(sourceFailuresList)) {
        const key = "review.failure." + group.kind;
        const action = t(key) === key ? t("review.failure.source_failure") : t(key);
        failList.append(el("li", {}, [
          el("strong", { textContent: [group.source, group.affected.size
            ? t("review.affectedCount", { n: group.affected.size }) : t("review.recovered")].filter(Boolean).join(" · ") }),
          el("div", { textContent: action }),
          el("details", { className: "failure-reasons" }, [
            el("summary", { textContent: t("review.issues") }),
            el("div", { className: "meta-muted", textContent: [...group.keys].join(" · ") }),
            ...[...group.reasons].map((reason) => el("div", { textContent: sanitizeDisplayText(reason) })),
          ]),
        ]));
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

  function pendingGroups(refs) {
    const all = reviewTools.reviewQueue(sortReferencesByRisk(refs), normalizeRiskLevel,
      (ref) => isReferenceAcknowledged(ref, state.acknowledgements));
    return { all, ...reviewTools.reviewGroups(all, normalizeRiskLevel) };
  }

  function reviewItems(refs) {
    return pendingGroups(refs)[state.reviewScope];
  }

  function setReviewKey(key) {
    state.reviewKey = key || null;
    state.enrichOpen = state.revisionOpen = false;
    $("revision-drawer").hidden = $("enrich-drawer").hidden = true;
    $("export-menu").open = $("rerun-menu").open = false;
    renderTriageStep();
    window.scrollTo({ top: 0, behavior: "instant" });
    const focused = state.reviewKey ? $("references-list").querySelector("h3")
      : !$("review-start").hidden ? $("review-start") : $("job-filename");
    if (focused && focused.tagName !== "BUTTON") focused.setAttribute("tabindex", "-1");
    focused?.focus({ preventScroll: true });
  }

  function renderReferencesList(refs) {
    const unreviewed = $("unreviewed-only").checked;
    const candidates = unreviewed
      ? refs.filter((ref) => !isReferenceAcknowledged(ref, state.acknowledgements))
      : refs;
    $("references-empty-text").textContent = t(unreviewed && refs.length && !candidates.length
      ? "triage.allReviewed" : "triage.empty");
    const filtered = state.reviewKey ? refs.filter((r) => r.key === state.reviewKey) : filterReferences(candidates, {
      riskFilter: state.riskFilter,
      statusFilter: state.statusFilter,
      search: state.searchQuery,
      collapsePreprintDrift: state.collapsePreprintDrift,
    });

    const container = $("references-list");
    container.replaceChildren();

    if (!$("pdf-panel").hidden && !filtered.some((ref) => pdfViewer.selected(ref.key))) pdfViewer.close();
    if (!filtered.length) {
      $("references-empty").hidden = !refs.length && state.job?.status !== "completed";
      return;
    }
    $("references-empty").hidden = true;

    for (const ref of filtered) {
      container.append(buildReferenceCard(ref));
    }
  }

  function buildReferenceCard(ref) {
    const level = normalizeRiskLevel(ref);
    const isRetracted = isRetractedReference(ref);
    const isAcked = isReferenceAcknowledged(ref, state.acknowledgements);
    const isExpanded = state.reviewKey === ref.key || state.expandedKeys.has(ref.key);
    const evidence = reviewTools.evidenceFor(ref, normalizeSourceFailures(state.job.report.source_failures));

    const matches = Array.isArray(ref.corroborating_records) && ref.corroborating_records.length > 1;
    const headLeft = el("div", { className: "ref-head-left" }, [
      el("span", { className: `risk-badge risk-${level}`, textContent: t(`risk.${level}`) }),
      isRetracted
        ? el("span", { className: "retracted-badge", textContent: t("triage.retracted") })
        : null,
      el("span", {
        className: "status-chip",
        textContent: ref.locator_lookup?.records?.length ? t("locator.pending") :
          t(`status.short.${ref.status}`) || ref.status || "",
      }),
      matches ? el("span", { className: "record-agreement", textContent: t("review.matches"),
        title: t("review.matchesWhy") }) : null,
      el("code", { className: "key-chip", textContent: ref.key || "—" }),
    ]);

    if ((ref.source_page || ref.raw_reference) && /\.pdf$/i.test(state.job.filename)) {
      headLeft.append(el("button", {
        type: "button", className: "btn btn-xs btn-secondary pdf-location",
        textContent: ref.source_page ? "PDF · " + t("pdf.page", { n: ref.source_page }) : t("pdf.view"),
        onClick: () => pdfViewer.open(jobPdfs.get(state.jobId), ref),
      }));
    }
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
    const sourceUrl = safeHttpUrl(ref.api_data?.url || ref.evidence_url || ref.original_fields?.url || "");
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
      disabled: state.savingAcks.has(ref.key),
      onChange: (ev) => toggleAck(ref.key, ev.target.checked),
    });
    const ackLabel = el("label", { className: `ack-label${isAcked ? " is-checked" : ""}` }, [
      ackCheckbox,
      el("span", { textContent: t("triage.reviewed") }),
    ]);

    const headRight = el("div", { className: "ref-head-right" }, [extLinks, state.job.isDemo || state.reviewKey ? null : ackLabel]);

    const titleText = sanitizeDisplayText(
      ref.bib_title || ref.original_fields?.title || ref.api_data?.title || locatorLabel(ref) || t("triage.noTitle"),
      { repairHyphen: true }
    );
    const metaParts = [
      formatFieldValue(ref.bib_authors || ref.original_fields?.author, state.lang),
      ref.locator_lookup ? "" : formatFieldValue(ref.bib_year || ref.original_fields?.year, state.lang),
      ref.locator_lookup ? "" : ref.original_fields?.journal || ref.original_fields?.booktitle || ref.api_data?.venue || "",
    ].filter((part) => part && part !== t("field.empty"));

    const expandBtn = el("button", {
      type: "button",
      className: "btn btn-secondary btn-xs",
      "aria-expanded": String(isExpanded),
      hidden: !!state.reviewKey,
      textContent: isExpanded ? t("action.collapseEvidence") : t("action.expandEvidence"),
      onClick: () => {
        if (state.expandedKeys.has(ref.key)) state.expandedKeys.delete(ref.key);
        else state.expandedKeys.add(ref.key);
        const card = expandBtn.closest("article");
        const open = state.expandedKeys.has(ref.key);
        expandBtn.setAttribute("aria-expanded", String(open));
        expandBtn.textContent = t(open ? "action.collapseEvidence" : "action.expandEvidence");
        if (open) actionRow.after(buildEvidencePanel(ref));
        else card?.querySelector(".evidence-panel")?.remove();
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

    const contextCount = getCitationContextCount(ref.key);
    const claimBtnChildren = [t("claim.action")];
    if (contextCount > 0) {
      claimBtnChildren.push(
        el("span", { className: "claim-context-badge", textContent: String(contextCount) })
      );
    }
    const claimBtn = el(
      "button",
      {
        type: "button",
        className: "btn btn-secondary btn-xs btn-claim-check",
        title: contextCount > 0
          ? t("claim.contextHint", { count: contextCount })
          : t("claim.noContextHint"),
        onClick: () => runClaimCheck(ref, claimBtn),
      },
      claimBtnChildren
    );
    if (!state.job.isDemo) actionRow.append(claimBtn);

    if (level === "high" || level === "medium" || level === "unknown") {
      const invBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("action.investigate"),
        onClick: () => runInvestigate(ref, invBtn),
      });
      if (!state.job.isDemo) actionRow.append(invBtn);
    }

    let lead = sanitizeDisplayText(ref.hallucination_risk?.reasons?.[0] || ref.issues?.[0]);
    if (ref.locator_lookup && !isRetracted) lead = t("locator." + ref.locator_lookup.state);
    if (evidence.doiMiss && !isRetracted) lead = t("review.doiMiss");
    if (level === "low" && /\b[A-Z]+(?:_[A-Z]+)+\b/.test(lead)) lead = t("review.biblio");
    if (level === "unknown" && !lead) lead = t("review.incomplete");
    const card = el(
      "article",
      {
        className: `ref-card risk-${level}${isAcked ? " is-acknowledged" : ""}`,
        dataset: { key: ref.key, risk: level },
      },
      [
        el("div", { className: "ref-card-head" }, [headLeft, headRight]),
        lead && level !== "none"
          ? el("p", { className: "ref-lead", textContent: lead })
          : null,
        el("h3", { className: "ref-title", textContent: titleText }),
        metaParts.length ? el("p", { className: "ref-meta", textContent: metaParts.join(" · ") }) : null,
        level !== "none" || ref.extraction_review_required ? el("div", { className: "ref-advice" }, [
          el("span", { className: "source-basis", textContent: ref.locator_lookup?.records?.length
            ? t("locator.source") : evidence.source
            ? t("review.source", { source: evidence.source }) : t("review.noSource") }),
          el("span", { textContent: t("review." + evidence.action) }),
        ]) : null,
        actionRow,
      ]
    );

    if (pdfViewer.selected(ref.key)) card.classList.add("source-selected");
    if (isExpanded) {
      card.append(buildEvidencePanel(ref));
    }

    const claimState = state.claimChecks.get(ref.key);
    if (claimState) {
      const claimItems = normalizeClaimItems(claimState.raw, ref.key, state.lang);
      card.append(buildClaimCheckBox(claimItems, ref));
    }

    const investigation = state.investigations.get(ref.key);
    if (investigation) {
      card.append(buildInvestigationBox(investigation));
    }

    return card;
  }

  function evidenceCell(row, index, before, changed, after) {
    if (row.field === "retraction" && index === 1) {
      const records = row.sourceValue.split(/;\s+/).map((part) =>
        /^Retraction \(DOI: (10\.\d{4,9}\/[^\s<>]+)\)$/i.exec(part));
      if (records.every(Boolean)) {
        return [el("strong", { textContent: t("retraction.true") }),
          ...records.map(([, doi]) => el("a", {
            className: "notice-doi", href: "https://doi.org/" + doi, target: "_blank",
            rel: "noopener noreferrer", textContent: doi,
          }))];
      }
    }
    return [before, changed ? el("mark", { textContent: changed }) : null, after];
  }

  function comparisonRecords(records, matched = false) {
    if (!Array.isArray(records) || records.length < 2) return null;
    // A shared title is a display shortcut only. Keep every distinct source link.
    const shared = records[0].title && records.every((item) => item.title === records[0].title);
    return el("section", { className: matched ? "tied-records matched-records" : "tied-records" }, [
      el("strong", { textContent: t(matched ? "review.matches" : "review.ties") + " · " + records.length }),
      matched ? el("span", { className: "match-reason", textContent: t("review.matchesWhy") }) : null,
      shared && !matched ? el("div", { className: "tie-title", textContent: records[0].title }) : null,
      el("ol", {}, records.map((record) => {
        const doi = String(record.doi || "").replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "");
        const arxiv = record.arxiv_id;
        const recordUrl = safeHttpUrl(record.url);
        const forum = recordUrl && new URL(recordUrl).hostname === "openreview.net"
          ? new URL(recordUrl).searchParams.get("id") : "";
        const href = forum ? recordUrl : safeHttpUrl(doi ? "https://doi.org/" + doi :
          arxiv ? "https://arxiv.org/abs/" + arxiv : recordUrl);
        const label = forum ? "OpenReview · " + forum : doi || (arxiv ? "arXiv:" + arxiv : href);
        const source = record.metadata_route === "dblp_via_openreview"
          ? t("review.via") : reviewTools.sourceName(record.source);
        return el("li", {}, [
          shared ? null : el("div", { className: "tie-title", textContent: record.title }),
          el("div", { className: "tie-info" }, [
            el("b", { textContent: [source, record.year].filter(Boolean).join(" · ") }),
            el("span", { textContent: record.venue }),
            href ? el("a", { href, target: "_blank", rel: "noopener noreferrer", textContent: label }) : null,
          ]),
        ]);
      })),
    ]);
  }

  function locatorEvidence(ref) {
    const submitted = ref.resolved_fields || ref.original_fields || {};
    const lookup = ref.locator_lookup;
    return el("div", { className: "locator-list" }, [
      lookup.state === "failed" ? el("p", { textContent: t("locator.retained") }) : null,
      ...lookup.records.map((record) => {
        const href = safeHttpUrl(record.url);
        const conflicts = record.conflicts || [];
        const fields = [
          ["pages", "locator.page", record.first_page || record.article_number || record.pages],
          ["author", "field.author", (record.authors || []).join(", ")],
          ["year", "field.year", record.year],
        ];
        return el("section", { className: "locator-record" }, [
          el("strong", { textContent: record.title }),
          el("div", { className: "locator-meta", textContent: [
            record.venue, record.volume, record.pages || record.article_number || record.first_page, record.year,
          ].filter(Boolean).join(" · ") }),
          el("div", { textContent: (record.authors || []).join(", ") }),
          ...fields.filter(([field]) => conflicts.includes(field)).map(([field, label, value]) =>
            el("div", { className: "locator-diff" }, [
              el("b", { textContent: t(label) }),
              el("span", { textContent: t("diff.submitted") + " · " + submitted[field] }),
              el("span", { textContent: "Crossref · " + (value || "—") }),
            ])),
          conflicts.includes("retracted") ? el("b", { className: "locator-diff", textContent: t("locator.retracted") }) : null,
          href ? el("a", { href, rel: "noopener noreferrer", target: "_blank", textContent: record.doi }) : null,
        ]);
      }),
    ]);
  }

  function buildEvidencePanel(ref) {
    const diffRows = buildFieldDiffRows(ref, state.lang);
    if (state.reviewKey) {
      const priority = (row) => {
        if (row.field === "retraction" && isRetractedReference(ref)) return 0;
        if (["mismatch", "invalid_input"].includes(row.state)) return 1;
        if (row.state === "needs_review") return 2;
        return 3;
      };
      diffRows.sort((a, b) => priority(a) - priority(b));
    }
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
            ...fieldDifference(row).map(([before, changed, after], i) =>
              el("td", {
                className: "diff-val-col",
                dataset: { label: t(i === 0 ? "diff.submitted" : "diff.source") },
              }, evidenceCell(row, i, before, changed, after))
            ),
            el("td", { className: "diff-state-col", dataset: { label: t("diff.state") } }, [
              el("span", { className: `check-pill state-${row.state}`, textContent: row.stateLabel }),
            ]),
          ])
        )
      ),
    ]);

    const panel = el("div", { className: "evidence-panel" }, [
      ref.locator_lookup && /\band\s+others\s*$/i.test(ref.original_fields?.author || "")
        ? el("p", { className: "lookup-note", textContent: t("preview.partialHint") }) : null,
      (ref.manual_only || ref.extraction_review_required || ref.locator_lookup) && ref.raw_reference
        ? el("details", { className: "extract-original", open: true }, [
          el("summary", { textContent: t("preview.original") }),
          el("p", { textContent: ref.raw_reference }),
        ]) : null,
      comparisonRecords(ref.tied_candidates),
      comparisonRecords(ref.corroborating_records, true),
      ref.locator_lookup?.records?.length ? locatorEvidence(ref) :
        el("div", { className: "diff-table-wrap" }, [table]),
    ]);

    const evidence = reviewTools.evidenceFor(ref, normalizeSourceFailures(state.job.report.source_failures));
    if (evidence.affected.length) {
      panel.append(el("p", { className: "lookup-note", textContent: t("review.affected", {
        names: evidence.affected.join(" · "),
      }) }));
    }
    const links = reviewTools.submittedLinks(ref).map(({ field, url, resource }) => {
      const href = safeHttpUrl(url);
      const host = new URL(href).host;
      const known = ["github_repository", "huggingface_model", "huggingface_dataset", "nvd_cve"]
        .includes(resource?.kind);
      const versions = known ? [
        resource.kind !== "nvd_cve" && !resource.declared_version && !resource.revision && t("review.noVersion"),
        resource.declared_version && t("review.declaredVersion", { value: resource.declared_version }),
        resource.revision && t("review.revision", { value: resource.revision }),
      ].filter(Boolean) : [];
      return el("div", { className: "submitted-record" }, [
        el("a", {
          href, target: "_blank", rel: "noopener noreferrer", title: href,
          textContent: (known ? resource.identifier : host + new URL(href).pathname) + " ↗",
        }),
        el("span", { textContent: [known && host, field, ...versions].filter(Boolean).join(" · ") }),
        known ? el("p", { textContent: t("review." + resource.kind) }) : null,
      ]);
    });
    if (links.length) panel.prepend(el("div", { className: "submitted-links" }, [
      el("strong", { textContent: t("review.submittedLinks") }), ...links,
    ]));
    const rejected = reviewTools.rejectedCandidates(ref);
    if (rejected.length) {
      panel.append(el("details", { className: "raw-trace-drawer", open: evidence.action === "nearTitle" }, [
        el("summary", { textContent: t("review.candidates") }),
        ...rejected.map((item) => el("p", {}, [
          el("span", { textContent: [reviewTools.sourceName(item.source), item.title,
            item.year, (item.authors || []).join(", ")].filter(Boolean).join(" · ") }),
          item.doi ? el("a", { className: "ext-link", href: "https://doi.org/" + item.doi,
            target: "_blank", rel: "noopener noreferrer", textContent: item.doi }) : null,
        ])),
      ]));
    }
    const reasons = ref.hallucination_risk?.reasons || [];
    const includeFirst = normalizeRiskLevel(ref) === "low" && /\b[A-Z]+(?:_[A-Z]+)+\b/.test(reasons[0]);
    const details = [...new Set([...reasons.slice(includeFirst ? 0 : 1), ...(ref.issues || [])])];
    if (details.length) panel.append(el("details", { className: "raw-trace-drawer" }, [
      el("summary", { textContent: t("review.issues") }),
      el("ul", { className: "ref-reasons" }, details.map((msg) => el("li", { textContent: sanitizeDisplayText(msg) }))),
    ]));

    // Deduplicated release/publication date records (never rendered twice)
    const releases = deduplicateReleases(ref);
    if (releases.length) {
      panel.append(el("details", { className: "raw-trace-drawer" }, [
        el("summary", { textContent: t("triage.releases") }),
        el("ul", { className: "trace-list" }, releases.map((r) =>
          el("li", { textContent: [r.tag, r.date].filter(Boolean).join(" · ") }))),
      ]));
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

  function getCitationContextCount(key) {
    const jobCounts = state.job?.citation_context_counts;
    if (jobCounts && typeof jobCounts[key] === "number") return jobCounts[key];
    const localCtxs = state.citationContexts?.[key];
    if (Array.isArray(localCtxs)) return localCtxs.length;
    return 0;
  }

  function buildClaimCheckBox(items, ref = null) {
    const box = el("div", { className: "claim-check-box" });
    if (!items.length) {
      box.append(el("p", { className: "meta-muted", textContent: t("claim.noResult") }));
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

    const refKey = ref?.key || items[0]?.key || "";
    const needsManualContext =
      ref &&
      !state.job?.isDemo &&
      (getCitationContextCount(refKey) === 0 ||
        items.some((it) => !it.claimQuote || it.verdict === "NO_CONTEXT"));
    if (needsManualContext) {
      const textarea = el("textarea", {
        className: "claim-manual-input",
        rows: "2",
        placeholder: t("claim.manualPlaceholder"),
        "aria-label": t("claim.manualLabel"),
      });
      textarea.value = state.manualClaimTexts.get(refKey) || "";
      textarea.addEventListener("input", () => {
        state.manualClaimTexts.set(refKey, textarea.value);
      });
      const submitBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-xs",
        textContent: t("claim.manualRun"),
        onClick: () => {
          const text = textarea.value.trim();
          if (!text) {
            textarea.focus();
            return;
          }
          state.manualClaimTexts.set(refKey, text);
          runClaimCheck(ref, submitBtn, text);
        },
      });
      box.append(
        el("div", { className: "claim-manual-form" }, [
          el("label", { className: "field-micro-label", textContent: t("claim.manualLabel") }),
          textarea,
          el("div", { className: "claim-manual-actions" }, [submitBtn]),
        ])
      );
    }

    box.append(el("p", { className: "claim-disclaimer", textContent: items[0]?.disclaimer || t("claim.disclaimer") }));
    return box;
  }

  async function runClaimCheck(ref, button, manualSentence = "") {
    if (!state.jobId) return;
    const origLabel = button.textContent;
    button.disabled = true;
    button.textContent = t("claim.checking");
    const generation = state.jobGeneration;
    try {
      const settings = currentSettingsPayload();
      const body = {
        keys: [ref.key],
        lang: state.lang,
      };
      const pasted = String(manualSentence || state.manualClaimTexts.get(ref.key) || "").trim();
      if (pasted && (manualSentence || getCitationContextCount(ref.key) === 0)) {
        body.contexts = {
          [ref.key]: [
            {
              file: "manual",
              line: 0,
              section: "",
              sentence: pasted,
              context: pasted,
            },
          ],
        };
      }
      if (settings.provider?.enabled) body.provider = settings.provider;
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/claims`, {
        method: "POST",
        body,
      });
      if (generation !== state.jobGeneration) return;
      const items = normalizeClaimItems(resp, ref.key, state.lang);
      state.claimChecks.set(ref.key, { raw: resp, items });
      renderReferencesList(state.job?.report?.references || []);
    } catch (err) {
      if (generation !== state.jobGeneration) return;
      showError(err.message, { showSettings: /api|key|provider/i.test(err.message) });
    } finally {
      button.disabled = false;
      button.textContent = origLabel || t("claim.action");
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
      if (state.jobId !== childId || state.job?.status !== "completed") return;
      state.compareCache.set(convKey, data);
      if (state.jobId === childId) renderTriageStep();
    } catch {
      state.compareCache.set(convKey, {});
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
    const generation = state.jobGeneration;
    try {
      const venueStyle = $("enrich-venue-style").value || "preserve";
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/enrich`, {
        method: "POST",
        body: { venue_style: venueStyle, lang: state.lang },
      });
      if (generation !== state.jobGeneration) return;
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
      if (generation !== state.jobGeneration) return;
      showError(err.message, { showSettings: false });
    } finally {
      btn.disabled = false;
      btn.textContent = t("enrich.generate");
    }
  }

  async function runInvestigate(ref, button) {
    button.disabled = true;
    button.textContent = t("action.investigating");
    const generation = state.jobGeneration;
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
      if (generation !== state.jobGeneration) return;
      state.investigations.set(ref.key, resp);
      renderReferencesList(state.job?.report?.references || []);
    } catch (err) {
      if (generation !== state.jobGeneration) return;
      showError(err.message, { showSettings: true });
    } finally {
      button.disabled = false;
      button.textContent = t("action.investigate");
    }
  }

  async function toggleAck(key, acknowledged, advance = false) {
    if (!state.jobId || state.job?.isDemo || state.savingAcks.has(key)) return;
    const jobId = state.jobId;
    const generation = state.jobGeneration;
    const active = () => state.jobId === jobId && state.jobGeneration === generation;
    const refs = state.job.report.references;
    const queue = advance ? reviewItems(refs) : [];
    const index = queue.findIndex((item) => item.key === key);
    state.savingAcks.add(key);
    clearError();
    renderTriageStep();
    try {
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/ack`, {
        method: "POST",
        body: { key, acknowledged },
      });
      if (!active()) return;
      // The server returns a full map, but concurrent saves may finish out of order.
      // Apply only this key and never overwrite a more recent save for another row.
      const saved = resp.acknowledgements;
      const item = saved && Object.hasOwn(saved, key) ? saved[key] : { acknowledged };
      state.acknowledgements = { ...state.acknowledgements, [key]: item };
      state.savingAcks.delete(key);
      if (advance && state.reviewKey === key) {
        const groups = pendingGroups(refs);
        const pending = groups[state.reviewScope];
        setReviewKey((pending[index] || pending[0])?.key);
        if (!pending.length) {
          toast(groups.all.length ? t("review.groupDone", { n: groups.all.length }) : t("review.done"));
        }
      } else {
        renderTriageStep();
      }
    } catch (err) {
      if (!active()) return;
      state.savingAcks.delete(key);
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
    const generation = state.jobGeneration;
    try {
      const reviseBody = { mode, selections, rerun };
      if (state.job?.base_fingerprint) {
        reviseBody.base_fingerprint = state.job.base_fingerprint;
      }
      const resp = await apiJson(`/api/jobs/${encodeURIComponent(state.jobId)}/revise`, {
        method: "POST",
        body: reviseBody,
      });
      if (generation !== state.jobGeneration) return;
      const patch = resp.bib_patch || {};
      state.lastPatchBib = patch.patched_bib || "";
      state.lastPatchDiff = patch.unified_diff || "";
      renderUnifiedDiff(state.lastPatchDiff, patch.skipped || []);

      if (mode === "apply" && !rerun && state.lastPatchBib) {
        downloadTextBlob(state.lastPatchBib, "references.revised.bib", "text/plain;charset=utf-8");
        toast(t("toast.exported"));
      }
      if (resp.child_job_id) {
        if (jobPdfs.has(state.jobId)) jobPdfs.set(resp.child_job_id, jobPdfs.get(state.jobId));
        state.busy = true;
        displayJob({
          id: resp.child_job_id,
          status: "queued",
          filename: state.job.filename,
          progress: { checked: 0, total: state.job.progress?.total ?? 0 },
        });
        pollJob(state.jobId);
      }
    } catch (err) {
      if (generation !== state.jobGeneration) return;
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
    if (state.job?.status !== "completed" || state.job.isDemo) return;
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

  async function continueUnverified(keys = null) {
    if (!state.jobId || state.job.isDemo || state.busy) return;
    const jobId = state.jobId;
    state.busy = true;
    $("rerun-menu").open = false;
    try {
      const response = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}/continue`, {
        method: "POST",
        body: keys ? { keys } : {},
      });
      if (state.jobId !== jobId) return;
      if (response.status === "running") {
        state.compareCache.clear();
        state.job.status = "running";
        state.job.progress = { ...state.job.progress, phase: "follow_up" };
        renderTriageStep();
        toast(t("toast.followupStarted"));
      }
      pollJob(jobId);
    } catch (err) {
      if (state.jobId !== jobId) return;
      state.busy = false;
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

    for (const job of state.recentJobs.slice(0, 3)) {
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

  /* ---------- Local history and batch queue ---------- */

  let history = [];
  let batchFiles = [];
  const jobPdfs = new Map();
  const pdfViewer = window.CiteSievePDF.createViewer({ $, t });
  const deletedJobs = new Set();
  const tasks = $("tasks-dialog");
  const activeJob = (status) => status === "queued" || status === "running";

  function taskError(err) {
    $("tasks-error").hidden = !err;
    $("tasks-error").textContent = err?.message || "";
  }

  function taskRow(row, index = null) {
    const id = row.jobId || row.id;
    const active = activeJob(row.status);
    const deleted = deletedJobs.has(id);
    const { checked = 0, total = 0 } = row.progress || {};
    const label = deleted ? t("tasks.deleted")
      : t(["pending", "previewing", "skipped"].includes(row.status) ? "tasks." + row.status : "job." + row.status, { checked, total });
    const detail = el("div", { className: "task-detail" }, [
      el("strong", { textContent: row.filename }),
      el("div", { className: "task-meta", textContent: [
        row.created_at && new Date(row.created_at).toLocaleString(state.lang === "zh" ? "zh-CN" : "en"),
        label, !deleted && total && row.status !== "running" ? checked + "/" + total : "",
      ].filter(Boolean).join(" · ") }),
    ]);
    const counts = row.riskCounts || row.risk_counts;
    if (counts && row.status === "completed" && !deleted) {
      const strip = el("div", { className: "task-risks" });
      for (const level of ["high", "medium", "low", "unknown", "none"]) {
        if (counts[level]) strip.append(el("span", {
          className: "risk-badge risk-" + level,
          textContent: t("risk." + level) + " " + counts[level],
        }));
      }
      detail.append(strip);
    }
    const note = row.reason === "no_entries" ? t("tasks.noEntries") : row.error;
    if (note) detail.append(el("div", { className: "task-error", textContent: note }));
    if (row.diagnostics?.length) {
      detail.append(el("details", { className: "task-meta" }, [
        el("summary", { textContent: t("details.diagnostics") + " (" + row.diagnostics.length + ")" }),
        ...row.diagnostics.map((item) => el("p", { textContent: item.message || item.code })),
      ]));
    }
    const actions = el("div", { className: "task-actions" });
    if (id && !deleted) {
      actions.append(el("button", {
        type: "button", className: "btn btn-sm btn-secondary task-open", textContent: t("tasks.open"),
        onClick: () => { tasks.close(); openRecentJob(id); },
      }));
      if (index === null && !active) {
        actions.append(el("button", {
          type: "button", className: "btn btn-sm btn-ghost task-delete", textContent: t("tasks.delete"),
          onClick: async () => {
            if (!window.confirm(t("tasks.confirm", { file: row.filename }))) return;
            try {
              await apiJson(`/api/jobs/${encodeURIComponent(id)}/delete`, { method: "POST", body: {} });
              deletedJobs.add(id);
              jobPdfs.delete(id);
              if (state.jobId === id) {
                pdfViewer.close();
                state.jobId = state.job = null;
                $("references-list").replaceChildren();
                goToStep(1);
              }
              await Promise.all([loadHistory(), refreshBootstrapRecentJobs()]);
            } catch (err) { taskError(err); }
          },
        }));
      }
    } else if (row.status === "skipped" && batchFiles[index]) {
      actions.append(el("button", {
        type: "button", className: "btn btn-sm btn-secondary", textContent: t("tasks.review"),
        onClick: () => {
          tasks.close();
          goToStep(1);
          setInputMode("file");
          selectFile(batchFiles[index]);
          runPreview();
        },
      }));
    }
    return el("div", { className: "task-row" }, [detail, actions]);
  }

  function renderHistory() {
    const query = $("history-search").value.toLowerCase().trim();
    const status = $("history-filter").value;
    const rows = history.filter((row) => row.filename.toLowerCase().includes(query)
      && (status === "all" || (status === "active" ? activeJob(row.status) : status === row.status)));
    $("history-rows").replaceChildren(...rows.map((row) => taskRow(row)));
    if (!rows.length) $("history-rows").textContent = t("tasks.empty");
  }

  async function loadHistory() {
    taskError(null);
    $("history-rows").textContent = t("tasks.wait");
    try {
      const data = await apiJson("/api/jobs");
      history = data.jobs;
      renderHistory();
    } catch (err) {
      $("history-rows").replaceChildren();
      taskError(err);
    }
  }

  function renderBatch({ rows, running, stopping }) {
    const finished = rows.filter((r) => ["failed", "skipped", "cancelled", "completed"].includes(r.status)).length;
    $("batch-count").textContent = rows.length
      ? t("tasks.done", { n: finished, total: rows.length }) : t("tasks.selected", { n: batchFiles.length });
    const done = !running && rows.length > 0;
    if (done) {
      const ok = rows.filter((r) => r.status === "completed").length;
      const review = rows.filter((r) => r.status === "skipped").length;
      $("batch-count").textContent = t("tasks.summary", { ok, review, failed: rows.length - ok - review });
    }
    $("batch-start").textContent = t(done ? "tasks.again" : "tasks.start");
    $("batch-badge").textContent = running ? finished + "/" + rows.length : "";
    $("batch-choose").disabled = running;
    $("batch-start").hidden = running;
    $("batch-start").disabled = !batchFiles.length;
    $("batch-stop").hidden = !running;
    $("batch-stop").disabled = stopping;
    const visible = rows.length ? rows : batchFiles.map((file) => ({ filename: file.name, status: "pending" }));
    $("batch-rows").replaceChildren(...visible.map((row, i) => {
      if (row.jobId && !deletedJobs.has(row.jobId) && /\.pdf$/i.test(row.filename)) {
        jobPdfs.set(row.jobId, batchFiles[i]);
      }
      return taskRow(row, i);
    }));
  }

  const batch = window.CiteSieveBatch.createBatchRunner({
    apiJson, readFilePayload, settings: currentSettingsPayload, onChange: renderBatch,
  });
  let batchSelected = false;
  function showTasks(mode) {
    taskError(null);
    $("tasks-title").textContent = t("tasks." + mode);
    $("batch-view").hidden = mode !== "batch";
    $("history-view").hidden = mode !== "history";
    if (mode === "history") loadHistory();
    else renderBatch(batchSelected ? { rows: [], running: false } : batch.getState());
    tasks.showModal();
  }
  $("batch-open").onclick = () => showTasks("batch");
  $("history-open").onclick = () => showTasks("history");
  $("tasks-close").onclick = () => tasks.close();
  $("history-search").oninput = renderHistory;
  $("history-filter").onchange = renderHistory;
  $("history-refresh").onclick = loadHistory;
  $("batch-choose").onclick = () => $("batch-files").click();
  $("batch-files").onchange = () => {
    if (batch.getState().running || !$("batch-files").files.length) return;
    batchFiles = Array.from($("batch-files").files);
    $("batch-files").value = "";
    batchSelected = true;
    renderBatch({ rows: [], running: false });
  };
  $("batch-start").onclick = async () => {
    batchSelected = false;
    taskError(null);
    try { await batch.start(batchFiles); }
    catch (err) { taskError(err); }
    await refreshBootstrapRecentJobs();
  };
  $("batch-stop").onclick = () => batch.stop();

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
  dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      $("file-input").click();
    }
  });
  dropzone.addEventListener("dragover", (ev) => {
    ev.preventDefault();
    dropzone.classList.add("is-dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("is-dragover"));
  dropzone.addEventListener("drop", (ev) => {
    ev.preventDefault();
    dropzone.classList.remove("is-dragover");
    const files = ev.dataTransfer?.files;
    if (files?.length > 1) {
      if (!batch.getState().running) {
        batchFiles = Array.from(files);
        batchSelected = true;
      }
      showTasks("batch");
    } else if (files?.length) selectFile(files[0]);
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

  for (const button of document.querySelectorAll("[data-demo-key]")) {
    button.onclick = () => openRecentJob(null, true, button.dataset.demoKey);
  }
  $("demo-open").addEventListener("click", () => openRecentJob(null, true));
  $("demo-back").addEventListener("click", () => goToStep(1));
  $("show-failures").addEventListener("click", () => {
    $("run-details-drawer").open = true;
    $("run-failures-list").scrollIntoView({ block: "start" });
  });
  $("retry-affected").addEventListener("click", () => continueUnverified(affectedKeys(state.job.report, { retryable: true })));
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
  for (const key of ["all", "flagged", "partial", "locators"]) {
    $("preview-" + key).addEventListener("click", () =>
      showPreviewPage(0, state.previewGroup === key ? "all" : key));
  }
  $("confirm-extraction-top").addEventListener("change", (ev) =>
    syncExtractionConfirmation(ev.target.checked)
  );
  $("confirm-extraction-bottom").addEventListener("change", (ev) =>
    syncExtractionConfirmation(ev.target.checked)
  );
  $("start-audit-top").addEventListener("click", startAudit);
  $("start-audit-bottom").addEventListener("click", startAudit);

  // Review one flagged reference at a time, independently of list filters.
  $("review-start").addEventListener("click", () => {
    setReviewKey(reviewItems(state.job.report.references)[0]?.key);
  });
  $("review-exit").addEventListener("click", () => setReviewKey(null));
  $("review-confirm").addEventListener("click", () => {
    if (state.reviewKey) toggleAck(state.reviewKey, true, true);
  });
  for (const [id, delta] of [["review-prev", -1], ["review-next", 1]]) {
    $(id).addEventListener("click", () => {
      const queue = reviewItems(state.job.report.references);
      const target = queue[queue.findIndex((ref) => ref.key === state.reviewKey) + delta];
      if (target) setReviewKey(target.key);
    });
  }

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

  $("unreviewed-only").addEventListener("change", () => {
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
    $("unreviewed-only").checked = false;
    renderTriageStep();
  });

  $("cancel-job-btn").addEventListener("click", cancelActiveJob);
  $("rerun-continue-btn").addEventListener("click", () => continueUnverified());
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

  const bootstrapReady = apiJson("/api/bootstrap")
    .then((data) => {
      state.token = data.token || "";
      $("app-version").textContent = data.version ? `v${data.version}` : "";
      // A late language default must not rebuild a focused demo or edited preview.
      if (!state.preview && !state.job && data.lang !== state.lang &&
          !localStorage.getItem("citesieve-lang") && (data.lang === "zh" || data.lang === "en")) {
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
  affectedKeys,
  normalizeRiskLevel,
  sortReferencesByRisk,
  formatSimilarity,
  sanitizeDisplayText,
  formatFieldValue,
  matchesSearch,
  isBenignPreprintYearDrift,
  filterReferences,
  buildFieldDiffRows,
  fieldDifference,
  deduplicateReleases,
  buildRequestHeaders,
  safeHttpUrl,
  buildScholarUrl,
  computeStepStates,
  mergePreviewRows,
  previewWindow,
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
