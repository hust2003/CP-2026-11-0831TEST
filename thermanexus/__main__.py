"""``python -m thermanexus`` 默认入口——委托赛题提交包统一入口。

ThermaNexus 是纯库（无默认业务入口），``python -m thermanexus`` 直接转发到
``thermanexus.competition`` 的 CLI，便于一键运行赛题全管线::

    python -m thermanexus                                   # 运行全部三场景
    python -m thermanexus --scenario virtual-south-001      # 单场景
    python -m thermanexus --all                             # 全管线 + 报告 + 数据表

如需单独调用 competition CLI，等价写法::

    python -m thermanexus.competition --all
"""

from __future__ import annotations

from thermanexus.competition import main

if __name__ == "__main__":
    raise SystemExit(main())
