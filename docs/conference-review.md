# 第四阶段 · 会议论文多来源核对

## 工作台变化

当会议论文集和 OpenReview 记录同分时，只有全部最高分候选都满足严格条件，工作台才显示「多来源一致」。展开字段对照，可查看每条来源的场所和链接，DBLP 经 OpenReview 收录的记录会标明路径。HTML 和 Markdown 报告同时保留来源。来源之间可能共享数据，这个标记只表示书目字段一致。

首轮匹配要求原有核查全部通过，且用户没有提交待判定的 DOI 或 arXiv 编号。规则限于 Crossref 正式论文集记录和有明确主会依据的 OpenReview 记录，目前覆盖 NeurIPS、CVPR、ICCV 和 EMNLP 的部分格式。题名、作者名单及顺序、年份、主会必须一致，标识符不能冲突。信息缺失、预印本、仅投稿、撤稿、作者差异以及未支持的会议格式继续沿用原流程。

## 同输入回放

| 原有 206 条公开引用 | 高 | 中 | 低 | 未知 | 未见异常 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 本轮调整前 | 2 | 0 | 60 | 30 | 114 |
| 调整后 | 2 | 0 | 52 | 30 | 122 |

8 条引用原先只有候选同分提示。按风险非 none 计，需查看的条目从 92 条降至 84 条。两条高风险仍保留旧 PDF 提取缺陷。另有 100 条对抗用例全部进入高中风险。逐条对比共 337 次回放，包括原有 206 条、100 条对抗用例、两批 15 和 11 条独立输入及 5 条物理修复回归。与冻结基线相比，选中来源和查询结果均未改变。回放有重复论文及修复前后的同一引用，不能据此估算总体准确率或实际节省时间。

## 新样本与解析回归

第二批从三篇公开论文抽取 12 条，按预先规则去重后保留 11 条。基线为 1 条中风险、1 条低风险、8 条未知和 1 条未见异常。核物理样本中 4 条原文未列题名，仍须人工核实。生医样本的 ICD-9 引文年份与候选记录不同，保留中风险。这个小样本无法独立验证多来源合并效果。

其中 3 条 NLP 引用将年份独立写在题名前一个区块。修复后单独重新提取并查询这 3 条，2 条未见异常，1 条存在会议名称差异。原始基线保留。详见[第二批样本记录](holdout-round2.md)。

## 本地复现

以下命令在项目源码目录执行，使用已录制的公开来源响应。

```bash
mkdir -p tmp
cat benchmarks/real_public_recorded.jsonl benchmarks/real_public_additional.jsonl > tmp/public-206.jsonl
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --real-snapshot tmp/public-206.jsonl --out-dir tmp/extended --strict
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --dataset benchmarks/holdout_round2.jsonl --out-dir tmp/holdout2
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --dataset benchmarks/nlp_recheck.jsonl --out-dir tmp/nlp-recheck
```
