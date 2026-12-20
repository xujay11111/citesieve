# CiteSieve 第四阶段试用记录

最新结果见[第四阶段验收调查](stage4-audit.md)。下文保留早期试用基线。

## 复核分组与提取核对

- 导入时可以只看切分存疑的条目。表格显示原文，筛选后保留原始位置，禁止向隐藏的上一条合并。启动核查仍包含全部条目。未确认的提取问题会保留在复核队列。
- 逐条复核提供优先复核、待核实和书目瑕疵三个范围。已确认的条目退出队列，完成一组后提示其他组的剩余数量。同名候选共用题名，保留每一条的年份、场所和来源链接。
- 既有 206 条公开引用中有 60 条低风险，25 条包含候选同分，其中 20 条只有这一项问题。30 条未知中 23 条记录了未找到来源。相同作品的不同版本仍需查证。尚无用户耗时对照试验。

## 独立样本及修复

首次固定抽取 3 篇未参与此前评测的公开论文，每篇 5 条。初选另有一篇 PDF 未提取到引用，在核查前换样。15 条全部可回放，1 条高风险、2 条低风险、9 条未知、3 条未见异常。高风险占比 6.7%，未通过既有 2% 门槛。来源限流及超时影响检索覆盖。

[物理论文](https://arxiv.org/abs/1801.01206v1)的 5 条样本在原始回放中均存在题名混入作者或来源的情况。修复 Elsevier 数字式 BBL 解析后，27 条引用中 3 条标记待核对。对相同的 5 条重新提取并核查，4 条期刊引用匹配，另 1 条预印本提示原文缺年份。原录制与修复后样本分别保存，后者已用于调试。详见 [抽样记录](holdout-pilot.md)。

## 验收

- 524 项 Python 测试、36 项 Node 测试通过。Chromium、Firefox 和 WebKit 各 14 项工作台测试通过，Chromium 已计入 Python 总数。最终桌面排版调整后，用 Chromium 复看安装包桌面和窄屏页面。未测真机 Safari。
- 原有 100 条对抗用例与 206 条公开引用合并严格回放通过，2 条高风险保留旧版 PDF 切分缺陷。新试验结果单独报告。
- 仓库根目录执行下列命令可重新分析既有引用并检查独立样本，第二行预期退出码为 1。

```bash
PYTHONPATH=src python scripts/replay_review_causes.py
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --dataset benchmarks/holdout_public.jsonl --out-dir tmp/pilot --strict
PYTHONPATH=src python scripts/benchmark_runner.py --mode offline --dataset benchmarks/physics_recheck.jsonl --out-dir tmp/recheck
```
