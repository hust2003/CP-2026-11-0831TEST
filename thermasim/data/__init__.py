"""thermasim 数据装配层 —— 读 composed + derived → SimSpec。

从 ``data/composed/``（composer 产出：建筑围护结构 + 天气）和
``data/derived/``（thermanexus 产出：热源/管网/储热设计）组装
``contracts.sim_spec.SimSpec``，供 ``SimulationEngine`` 使用。

本层是 thermasim 读取外部数据的唯一入口，隔离文件系统细节。
"""
