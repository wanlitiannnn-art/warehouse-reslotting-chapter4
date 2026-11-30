# 第四章 · 轻型货架区库位重排案例

本项目配套第四章《智能仓储库位管理》，包含 2025 年 1–6 月月度案例、两阶段求解器、图表复算代码和 §4.7.2 的三道实践任务。

## 快速运行

求解和实践任务使用 Python 3.9 及以上版本的标准库。在项目根目录运行以下命令。

```bash
./run.sh smoke
./run.sh practice
./run.sh case-study 202501 --seconds 5
```

| 命令 | 用途 |
| --- | --- |
| `./run.sh smoke` | 用随包附带的 8 库位、50 订单算例检查求解器。 |
| `./run.sh exact` | 对同一小算例枚举可行布局并计算最优路线。可以传入至多 8 个库位的模拟算例路径。 |
| `./run.sh practice` | 依次复算三道实践任务。逐题说明见 [practice](practice/README.md)。 |
| `./run.sh case-study [月份]` | 从当月原布局出发独立重排。省略月份时运行 1–6 月。 |
| `./run.sh multi-cycle [截至月份]` | 在各期期初库存上应用此前的搬移方案，再求解当期。省略月份时运行完整六期。 |

可以用 `python3 src/chapter4.py` 代替 `./run.sh`，或通过
`CHAPTER4_PYTHON` 指定解释器。默认搬移上限为库位数的 30%，单个搬移单元最多
20 次搬移，每条搬移路线的距离上限为 10000。第一阶段默认 600 秒
（`smoke` 默认 2 秒），第二阶段达到 60 秒或完成 200 次迭代时停止。
可用 `--seconds`、`--iterations`、`--move-ratio` 和 `--output` 调整设置。

每次求解默认在 `result/run/` 下创建独立目录，写入 `settings.txt`、
`result.csv` 和 `sols/`。月度实验还会在 `orderPaths/` 中写入重排前后的订单路线。

## 案例数据

月度实验默认读取 [data/book](data/book/)。其中 `loc/` 保存 9,996 个轻型货架区库位及
相关作业区域的布局，`stock/` 保存各期期初库存，`pickDetail/` 保存各期订单与拣选明细。
每期共有 2,200–3,400 张订单。月份、订单数、空库位数及生成种子见
[generation.json](data/book/generation.json)。可用 `--data-root` 指定其他同结构的数据目录。

使用随包布局和默认种子重建案例时，生成器会创建 `data/book-rebuilt/`。
可用 `--output` 指定其他尚未存在的目录。

```bash
python3 tools/generate_book_data.py
```

## 复算书中图表

```bash
python3 -m pip install -r tools/requirements.txt
./run.sh book-figures
```

命令读取随包保存的 [六期运行结果](result/)，重绘图 4-10、4-16 至 4-19，
并将图片、`table-4-12.csv` 和 `sources.json` 写入一个新的 `figures-*` 目录。
六期独立重排存于按月份命名的目录。连续重排见
[multi-cycle-202501-202506](result/multi-cycle-202501-202506/)，
已生成的图表见 [figures-chapter4](result/figures-chapter4/)。
两种策略共用连续重排实际采用的 1 月方案，从 2 月开始比较是否继承此前的搬移方案。
`sources.json` 还记录了仅回放 1 月方案时，2、4、6 月的拣选距离降幅。
记录中的项目内路径均以项目根目录为基准。

如需从头求解并绘制新结果，可让两组实验使用同一个新的结果目录。

```bash
./run.sh case-study --output result/run
./run.sh multi-cycle --output result/run
./run.sh book-figures --runs result/run --output result/run
```

`book-figures` 默认选用六期齐全、第一阶段 600 秒和搬移比例 30% 的记录；
如用其他求解时限复算，可通过 `--seconds` 选取对应批次。

## 阅读代码

| 路径 | 内容 |
| --- | --- |
| [src/chapter4.py](src/chapter4.py) | 命令入口 |
| [src/reslotting/instance.py](src/reslotting/instance.py) | 库位、库存、FIFO 分配与订单路线 |
| [src/reslotting/search.py](src/reslotting/search.py) | 两阶段求解、ALNS 主循环与方案评价 |
| [src/reslotting/destroy_repair.py](src/reslotting/destroy_repair.py)、[vnd.py](src/reslotting/vnd.py) | 第一阶段的破坏修复和变邻域搜索 |
| [src/reslotting/routing.py](src/reslotting/routing.py)、[route_search.py](src/reslotting/route_search.py) | 搬移单元解码、路线校验和第二阶段优化 |
| [src/reslotting/exact.py](src/reslotting/exact.py)、[experiments.py](src/reslotting/experiments.py) | 小算例精确枚举、实验设置及结果导出 |
| [tools/](tools/) | 算例重建、订单路线绘制和图表复算 |
| [practice/](practice/README.md) | 实践任务解析和代码 |

Python 代码遵循[项目编码规范](PYTHON_STYLE.md)。
