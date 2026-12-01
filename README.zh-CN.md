# Batchlanding：供应商 CSV 交付审核台

[English](README.md) · [浏览器实录](https://master-626.github.io/batchlanding/watch.html) · [下载 v0.1.0](https://github.com/Master-626/batchlanding/releases/tag/v0.1.0) · [公开 CI](https://github.com/Master-626/batchlanding/actions/workflows/ci.yml)

![真实批次的入库对账工作台](docs/media/cover.png)

它回答的不是“这一列看起来像什么”，而是“**这家供应商交来的每一行，最后去了哪里？**” 第一次到货时，审核人看完各文件的数据特征，确认字段名、类型和空值规则；后续批次按同一份契约接收，或者因结构故障整批拦下。工作台在本机运行，不需要账号，也不会把输入传给在线服务。

## 先用样例走完一遍

准备 Python 3.11+ 虚拟环境；平台须有 DuckDB 2.0.1 适配的二进制 wheel。从发行页下载应用 wheel 和 `requirements.lock`：

~~~sh
python -m pip install --require-hashes -r requirements.lock
python -m pip install --no-deps ./batchlanding-0.1.0-py3-none-any.whl
batchlanding -w landing-desk serve
~~~

打开 **http://127.0.0.1:8765/**。界面是英文，按钮依次为：

1. **Create demo drop → Inspect sources**：生成、审核 12 份示例 CSV，而非只看第一份。展开 Cross-file drift，可查看列顺序、类型证据和前导零风险。
2. **Approve contract**：保留 ID 非空文本，units 用整数，observed_on 用允许空值的 ISO 日期。此步只保存契约版本，不会开始交付。
3. **Run batch → Verify delivery**：1200 行输入，1198 行接收，2 行拒收；每个来源都有独立计数和摘要。拒收票据只列文件名、逻辑行号、字段和原因，不显示原值。
4. 在 **Batch ledger** 查历史、按状态筛选、查看拒收、下载复验过的交付文件。在 **Contracts** 比较已批准版本。重放选择新的到货目录和原版本，不覆盖旧批次。

![真实拒收视图](docs/media/rejections.png)

## 接自己的文件

~~~sh
batchlanding -w warehouse import monday /path/to/supplier/export
batchlanding -w warehouse inspect monday --save monday-review.json
# 看过报告、必要时修改 suggestion（或用 --spec 指定单独的契约 JSON）后再确认
batchlanding -w warehouse approve monday-review.json --confirm
batchlanding -w warehouse run monday --contract v0001
batchlanding -w warehouse verify b000001
batchlanding -w warehouse rejects b000001
~~~

以上 ID 示例以空工作区为前提，实际以命令返回的 ID 为准。只处理指定目录下普通 CSV 文件，不递归，不移动原件。支持 UTF-8（含 BOM）、逗号或显式分号；字段类型支持文本、64 位整数、严格 ISO 日期。只把空字符串当作空值，**不会**自动去重、做主键唯一性检查、修补非法日期或猜小数。ID 保留前导零。

**坏值**拒收整条数据记录，其余行可交付；**坏结构**（重复或缺失表头、非法引号、不等宽行等）阻止整批交付。修正原始导出后用新批次名重放，旧失败记录会保留。程序中断后运行 `batchlanding -w warehouse recover`：它复核已经完整发布的交付，或将未发布的运行记为失败，不盲目重试。

## 如何验证，而不只相信计数

从源码包运行 `python examples/verify_handoff.py`。脚本从真实 Parquet 读取全部接收行，检查 ID、单位总数 68162、空日期数 158 和逻辑内容 SHA-256，再生成一个坏批次和一个可重放批次。UI 实录使用的修正样例还修好了两个坏值，因此实录里重放是 **1200 / 0**；这个命令行样例只修复表头，仍是 **1198 / 2**。

[离线安装与构建](docs/installation.md) · [架构、产物及故障边界](docs/architecture.md) · [真实性能记录](docs/performance.md) · [需求来源与竞品边界](docs/context.md)。工作区未加密；获准接收的 Parquet、原始 CSV、文件名和表头均可能含敏感信息。请保存在受操作系统访问控制保护的本地目录，不要公开工作区。脱离本地账本的摘要不是数字签名。

MIT 许可。本项目由 AI 协助开发；公开数据为原创合成样例，截图和视频来自真实运行的工作台。
