"""pytest session guard — 线程池上限（多核机器稳定性）。

256 核机器上 sklearn libgomp + OpenBLAS 会各自按全部核心展开线程池，
两者叠加可致原生段错误（`_place_substations` KMeans 400k 点实测复现，
崩溃帧在 libgomp）。此处 setdefault 设上限——不覆盖用户显式设置。

注意：必须在 numpy/sklearn/torch 首次导入前生效——本文件不 import 任何
数值库，pytest 收集测试模块前即加载，满足时序要求。
"""

import os

os.environ.setdefault("OMP_NUM_THREADS", "32")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "64")
