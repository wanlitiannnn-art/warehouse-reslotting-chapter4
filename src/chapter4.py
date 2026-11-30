"""运行第四章的库位重排实验、实践任务和图表复算。"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import sys
from typing import Optional

from reslotting import experiments
from reslotting.experiments import BOOK_DATA, ROOT

sys.path.insert(1, str(ROOT))
sys.path.insert(1, str(ROOT / "tools"))
sys.dont_write_bytecode = True


def practice() -> None:
    """Run the three worked examples from Section 4.7.2."""
    from practice.task_01.solve import main as task_one
    from practice.task_02.solve import main as task_two
    from practice.task_03.solve import main as task_three

    print("## 实践任务一 · 库位调整方案的构建与评价")
    task_one()
    print("\n## 实践任务二 · 搬移单元连接与路线优化")
    task_two()
    print("\n## 实践任务三 · 库位重排算法的参数实验")
    task_three()


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Dispatch a chapter solver or utility command."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] not in {"practice", "book-figures"}:
        experiments.main(arguments)
        return

    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("practice")
    plotting = subs.add_parser("book-figures")
    plotting.add_argument("--data-root", type=Path, default=BOOK_DATA)
    plotting.add_argument("--runs", type=Path, default=ROOT / "result")
    plotting.add_argument("--output", type=Path, default=ROOT / "result")
    plotting.add_argument("--seconds", type=float, default=600)
    args = parser.parse_args(arguments)
    if args.command == "practice":
        practice()
        return

    from book_figures import generate_book_figures

    try:
        output = generate_book_figures(
            args.data_root.resolve(), args.runs.resolve(),
            args.output.resolve(), args.seconds,
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print("书籍图形输出目录", output)


if __name__ == "__main__":
    main()
