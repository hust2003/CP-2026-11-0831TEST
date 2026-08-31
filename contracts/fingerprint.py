"""通用、无依赖的散列原语，用于派生缓存键。

仅依赖 Python 标准库——composer、thermanexus、thermasim 均可安全导入，
不引入循环依赖或传递依赖。

本模块是各项目包的「共享基础设施」层：散列算法（哪天 sha256 换 xxhash、
12 位改 16 位）只改这一处，全项目缓存键同步更新。

用法::

    from contracts.fingerprint import stable_hash

    # 标量
    key = stable_hash(lat, lon, year, season_start, season_end)

    # 混合类型（确定性）
    key = stable_hash("demand", tuple(zone_ids), n_clusters)

    # numpy 数组（duck-typing，无需 import numpy）
    key = stable_hash(some_ndarray)
"""

from __future__ import annotations

import hashlib


def stable_hash(*args: object) -> str:
    """确定性散列，返回 12 位十六进制字符串。

    参数类型处理规则（与原来 ``thermanexus.data.persistence._input_hash``
    完全一致，以保证现有缓存文件名不变）：

    - ``bytes`` 直接更新
    - 拥有 ``tobytes()`` 的对象（numpy 数组、memoryview 等）按字节更新
    - ``list`` / ``tuple`` → ``str(args).encode()``
    - ``int`` / ``float`` / ``str`` / ``bool`` → ``str(arg).encode()``
    - 其余 → ``repr(arg).encode()``
    """
    h = hashlib.sha256()
    for a in args:
        if isinstance(a, bytes):
            h.update(a)
        elif hasattr(a, "tobytes") and not isinstance(a, (bytearray,)):
            # numpy.ndarray / memoryview 等——duck-typing，不依赖 numpy
            h.update(a.tobytes())
        elif isinstance(a, (list, tuple, int, float, str, bool)):
            h.update(str(a).encode("utf-8"))
        else:
            h.update(repr(a).encode("utf-8"))
    return h.hexdigest()[:12]
