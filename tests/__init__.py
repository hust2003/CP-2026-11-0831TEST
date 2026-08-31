"""测试套件。

测试文件与原结构一致，import 路径需全局替换:
    from src.X import Y  →  from thermanexus.X import Y

测试文件:
    test_config.py       — 配置加载、Pydantic 验证
    test_building.py     — 1R1C 稳态/动态/原型
    test_weather.py      — 辐照、度时数、地温
    test_components.py   — 热源、储热、管段、管网图
    test_clustering.py   — KMedoids 选取、权重
    test_optimization.py — 约束工厂、目标函数、求解接口
    test_pareto.py       — Payoff 表、ε-网格、支配过滤
"""
