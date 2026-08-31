# ThermaNexus 推导体系引文总目

> 从 `docs/derivations/algorithm/`（01–19, 18 份）、`docs/derivations/physics/`（A1–H1, 18 份）、`docs/derivations/architecture/`（D1–D4, 4 份）、`docs/derivations/cross-disciplinary/`（X3–X5, 3 份）及 `_shared/`（5 份）的全部外部参考文献中提取。2026-06-17 更新——新增推导 13/14/D4/X4 的外部引用并入 J69–J72；二次更新——新增推导 X5 及 algorithm/01 补充引用并入 J73–J74；三次更新——新增推导 X3 并入 J75；四次更新——新增推导 15/19 并入 J76–J79（Toussaint 1980 + Bose 2013 替代 Xia 2013 + Toussaint 旧 DOI；Leighton & Rao 1999 替代 Menger 1927；Gusfield 1990 替代 Gomory & Hu 1961）。

---

## 1. 标准 / Standards

### 1.1 国家标准 GB / GB/T

| # | 标准号 | 名称 | 引用文件 |
|---|--------|------|----------|
| S01 | **GB 55015-2021** | 建筑节能与可再生能源利用通用规范 | A1, A2, _shared/demand-side |
| S02 | **GB 50736-2012** | 民用建筑供暖通风与空气调节设计规范 | A1, A2, C1, C3, C4, E1, _shared/demand-side, _shared/network-transport, 07 §1.1 |
| S03 | **GB 50189-2015** | 公共建筑节能设计标准 | A1, A2, _shared/demand-side |
| S04 | **GB 50176-2016** | 民用建筑热工设计规范 | A1, A2 |
| S05 | **GB/T 3091-2015** | 低压流体输送用焊接钢管 | H1 |
| S06 | **GB/T 20801.2-2020** | 压力管道规范 工业管道 第 2 部分：材料 | H1 |
| S09 | **GB/T 213-2008** | 煤的发热量测定方法 | B4, _shared/supply-side |
| S11 | **GB/T 15317-2009** | 燃煤工业锅炉能效限定值及能效等级 | B4 |

### 1.2 行业标准 JGJ

| # | 标准号 | 名称 | 引用文件 |
|---|--------|------|----------|
| S15 | **JGJ 134-2010** | 夏热冬冷地区居住建筑节能设计标准 | A1, A2, _shared/demand-side |

### 1.3 行业标准 CJJ / CJJ/T

| # | 标准号 | 名称 | 引用文件 |
|---|--------|------|----------|
| S16 | **CJJ/T 34-2022** | 城镇供热管网设计标准 | C1, C2, C3, C4, E1, E2, H1, _shared/cross-cutting, _shared/network-transport, 07 §1.1 |
| S17 | **CJJ 28-2014** | 城镇供热系统运行维护技术规程 | C1, C2, C3, C4, E1, H1, _shared/network-transport |

### 1.4 国际标准 ISO / EN

| # | 标准号 | 名称 | 引用文件 |
|---|--------|------|----------|
| S18 | **ISO 52016-1:2017** | Energy performance of buildings — Energy needs for heating and cooling, internal temperatures and sensible and latent heat loads — Part 1: Calculation procedures（取代 ISO 13790:2008） | A1, A2, _shared/demand-side, 08 |
| S20 | **ISO 9806:2025** | Solar energy — Solar thermal collectors — Test methods（取代 ISO 9806:2017，新增 PVT 混合集热器测试） | B3, F1 |

### 1.5 其他标准 / 指南

| # | 标准/文件 | 说明 | 引用文件 |
|---|----------|------|----------|
| S26 | **IAPWS IF-97 (2007)** | Revised Release on the IAPWS Industrial Formulation 1997 for the Thermodynamic Properties of Water and Steam | D1; B2 (行内), C2 (行内) |
| S27 | **IPCC 2006 Guidelines** | Vol.2 Ch.2 Stationary Combustion; Vol.4 Ch.4 AFOLU | B4, _shared/supply-side |

---

## 2. 期刊论文 / Journal Articles

### 2.1 供热 / 建筑 / 能源系统

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J01 | Staffell, I., Brett, D., Brandon, N., & Hawkes, A. (2012). A review of domestic heat pumps. *Energy & Environmental Science*, 5(11), 9291–9306. | 10.1039/c2ee22653g | B1, _shared/supply-side |
| J02 | Verhelst, C., Logist, F., Van Impe, J., & Helsen, L. (2012). Study of the optimal control problem formulation for modulating air-to-water heat pumps connected to a residential floor heating system. *Energy and Buildings*, 45, 43–53. | 10.1016/j.enbuild.2011.10.015 | B1, _shared/supply-side |
| J03 | Lund, H., Werner, S., Wiltshire, R., et al. (2014). 4th Generation District Heating (4GDH): Integrating smart thermal grids into future sustainable energy systems. *Energy*, 68, 1–11. | 10.1016/j.energy.2014.02.089 | E1; D4 |
| J05 | Zhang, L., Xia, J., Thorsen, J.E., Gudmundsson, O., Li, H., Svendsen, S. (2016). Technical, economic and environmental investigation of using district heating to prepare domestic hot water in Chinese multi-storey buildings. *Energy*, 116, 281–292. | 10.1016/j.energy.2016.09.019 | E1, 07 §1.2 |
| J06 | Su, C., Madani, H., Palm, B. (2019). Building heating solutions in China: A spatial techno-economic and environmental analysis. *Energy Conversion and Management*, 179, 201–218. | 10.1016/j.enconman.2018.10.062 | E1, 07 §1.2 |
| J07 | Michalak, P. (2014). The simple hourly method of EN ISO 13790 standard in Matlab/Simulink: A comparative study for the climatic conditions of Poland. *Energy*, 75, 568–578. | 10.1016/j.energy.2014.08.019 | A1, 08, A4 |
| J09 | Sibbitt, B., et al. (2012). The Performance of a High Solar Fraction Seasonal Storage District Heating System — Five Years of Operation. *Energy Procedia*, 30, 856–865. | 10.1016/j.egypro.2012.11.097 | D1 |
| J10 | Schmidt, T., Mangold, D., & Muller-Steinhagen, H. (2004). Central Solar Heating Plants with Seasonal Storage in Germany. *Solar Energy*, 76(1–3), 165–174. | 10.1016/j.solener.2003.07.025 | D1 |
| J11 | Bohm, B. (2000). On Transient Heat Losses from Buried District Heating Pipes. *International Journal of Energy Research*, 24(15), 1311–1334. | — | C1 |
| J73 | Bischi, A., Taccari, L., Martelli, E., Amaldi, E., Manzolini, G., Silva, P., Campanari, S., & Macchi, E. (2014). A detailed MILP optimization model for combined cooling, heat and power system operation planning. *Energy*, 74, 12–26. | 10.1016/j.energy.2014.02.042 | 01 §1.2, X5 §2, X5 §5 |

### 2.2 热电联产与碳捕集

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J12 | Beiron, J., Montanes, R.M., Normann, F., & Johnsson, F. (2020). Combined heat and power operational modes for increased product flexibility in a waste incineration plant. *Energy*, 202, 117696. | 10.1016/j.energy.2020.117696 | B2 |
| J13 | Beiron, J., Normann, F., & Johnsson, F. (2023). Carbon capture from combined heat and power plants — Impact on the supply and cost of electricity and district heating in cities. *International Journal of Greenhouse Gas Control*, 129, 103973. | 10.1016/j.ijggc.2023.103973 | B4, G1, _shared/cross-cutting, _shared/supply-side |
| J15 | Wang, L., Yang, Y., Dong, C., Morosuk, T., & Tsatsaronis, G. (2014). Multi-objective optimization of coal-fired power plants using differential evolution. *Applied Energy*, 115, 254–264. | 10.1016/j.apenergy.2013.11.005 | B2 |
| J16 | Abu-Zahra, M. R. M., Schneiders, L. H. J., Niederer, J. P. M., Feron, P. H. M., & Versteeg, G. F. (2007). CO₂ capture from power plants. Part I. A parametric study of the technical performance based on monoethanolamine. *International Journal of Greenhouse Gas Control*, 1(1), 37–46. | 10.1016/S1750-5836(06)00007-7 | G1, _shared/cross-cutting |
| J17 | Feron, P. H. M. (2010). Exploring the potential for improvement of the energy performance of coal fired power plants with post-combustion capture of carbon dioxide. *International Journal of Greenhouse Gas Control*, 4(2), 152–160. | 10.1016/j.ijggc.2009.10.018 | G1, _shared/cross-cutting |
| J19 | Jou, F.-Y., Mather, A. E., & Otto, F. D. (1995). The solubility of CO₂ in a 30 mass percent monoethanolamine solution. *Canadian Journal of Chemical Engineering*, 73(1), 140–147. | — | G1 |
| J20 | von Harbou, I., Imle, M., & Hasse, H. (2013). Modeling and simulation of reactive absorption processes for CO₂ capture. *Chemical Engineering Science*, 105, 179–190. | 10.1016/j.ces.2013.11.005 | G1 |

### 2.3 太阳能

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J22 | Bliss, R. W. (1959). The derivations of several 'plate-efficiency factors' useful in the design of flat-plate solar heat collectors. *Solar Energy*, 3(4), 55–64. | 10.1016/0038-092X(59)90006-4 | B3 |
| J23 | Zambolin, E. & Del Col, D. (2010). Experimental analysis of thermal performance of flat plate and evacuated tube solar collectors in stationary standard and daily conditions. *Solar Energy*, 84(8), 1382–1396. | 10.1016/j.solener.2010.04.020 | B3 |
| J24 | Tian, Z., Perers, B., Furbo, S. & Fan, J. (2017). Annual measured and simulated thermal performance analysis of a hybrid solar district heating plant. *Applied Energy*, 205, 417–427. | 10.1016/j.apenergy.2017.07.139 | B3 |
| J25 | Tschopp, D., Tian, Z., Berberich, M., Fan, J., Perers, B. & Furbo, S. (2020). Large-scale solar thermal systems in leading countries: A review and comparative study. *Applied Energy*, 270, 114997. | 10.1016/j.apenergy.2020.114997 | B3 |

### 2.4 生物质与燃烧

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J26 | Cherubini, F., & Strømman, A. H. (2011). Life cycle assessment of bioenergy systems: State of the art and future challenges. *Bioresource Technology*, 102(2), 437–451. | 10.1016/j.biortech.2010.08.010 | B4 |
| J27 | — 已合并至 J26（Cherubini 2011, Bioresource Technology）—— | — | — |

### 2.5 流体力学 / 管网

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J29 | Moody, L. F. (1944). Friction factors for pipe flow. *Transactions of the ASME*, 66(8), 671–684. | — | C2, C3 |
| J31 | Wagner, W. & Kruse, A. (1998). The IAPWS industrial formulation 1997 for the thermodynamic properties of water and steam (IAPWS-IF97). *Journal of Engineering for Gas Turbines and Power*, 122(1), 150–182. | — | C2 |
| J33 | Zhang, M., Wu, Q., Wen, J., Lin, Z., Fang, F., Chen, Q. (2021). Optimal operation of integrated electricity and heat system: A review of modeling and solution methods. *Renewable and Sustainable Energy Reviews*, 135, 110098. | 10.1016/j.rser.2020.110098 | C3, 06 §4 |

### 2.6 管网水力（会议 / 章节）

| # | 引用 | 说明 | 引用文件 |
|---|------|------|----------|
| J35 | Todini, E. (2011). On the convergence properties of the different pipe network algorithms. In *Water Distribution Systems Analysis 2010* (pp. 718–728). ASCE. | — | C3 |

### 2.7 热化学储热

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J36 | N'Tsoukpoe, K. E., Liu, H., Le Pierres, N., & Luo, L. (2009). A review on long-term sorption solar energy storage. *Renewable and Sustainable Energy Reviews*, 13(9), 2385–2396. | 10.1016/j.rser.2009.05.008 | D2 |
| J37 | N'Tsoukpoe, K. E., Schmidt, T., Rammelberg, H. U., Watts, B. A., & Ruck, W. K. L. (2014). A systematic multi-step screening of numerous salt hydrates for low temperature thermochemical energy storage. *Applied Energy*, 124, 1–16. | 10.1016/j.apenergy.2014.02.053 | D2, G1, _shared/cross-cutting |
| J39 | N'Tsoukpoe, K. E., Rammelberg, H. U., Fopah-Lele, A., Korhammer, K., Watts, B. A., Schmidt, T., & Ruck, W. K. L. (2015). A review on the use of calcium chloride in applied thermal engineering. *Applied Thermal Engineering*, 75, 513–531. | 10.1016/j.applthermaleng.2014.09.047 | E2 |
| J40 | Shkatulov, A.I., Aristov, Y.I. (2018). Thermochemical energy storage using LiNO₃-doped Mg(OH)₂: A dehydration study. *Energy Technology*, 6(9), 1844–1851. | 10.1002/ente.201800050 | D2 |
| J41 | Gaeini, M., Saris, B., Zondag, H. A., & Rindt, C. C. M. (2016). Effect of kinetics on the thermal performance of a sorption heat storage reactor. *Applied Thermal Engineering*, 102, 520–531. | 10.1016/j.applthermaleng.2016.03.055 | D2; D1 (行内) |
| J42 | Müller, D., et al. (2019). Tuning the performance of MgO for thermochemical energy storage by dehydration — From fundamentals to phase impurities. *Applied Energy*, 253, 113562. | 10.1016/j.apenergy.2019.113562 | D2 |
| J43 | Zhou, Z., et al. (2026). Performance enhancement strategies for magnesium oxide water based thermochemical energy storage. *Renewable and Sustainable Energy Reviews*, 117161. | 10.1016/j.rser.2026.117161 | D2 |
| J44 | Schaube, F., Woerner, A., & Tamme, R. (2011). High temperature thermochemical heat storage for concentrated solar power using gas-solid reactions. *Journal of Solar Energy Engineering*, 133(3), 031006. | — | D2 |

### 2.8 气象

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J45 | Perez, R., Ineichen, P., Seals, R., Michalsky, J. & Stewart, R. (1990). Modeling daylight availability and irradiance components from direct and global irradiance. *Solar Energy*, 44(5), 271–289. | 10.1016/0038-092X(90)90055-H | F1 |
| J46 | Erbs, D. G., Klein, S. A. & Duffie, J. A. (1982). Estimation of the diffuse radiation fraction for hourly, daily and monthly-average global radiation. *Solar Energy*, 28(4), 293–302. | 10.1016/0038-092X(82)90302-4 | F1 |
| J47 | Cooper, P. I. (1969). The absorption of solar radiation in solar stills. *Solar Energy*, 12(3), 333–346. | 10.1016/0038-092X(69)90047-4 | F1 |
| J49 | Finkelstein, J. M. & Schafer, R. E. (1971). Improved goodness-of-fit tests. *Biometrika*, 58(3), 641–645. | — | F1 |

### 2.9 过程集成 / 㶲分析

| # | 引用 | DOI | 引用文件 |
|---|------|-----|----------|
| J50 | Linnhoff, B. & Flower, J. R. (1978). Synthesis of heat exchanger networks: I. Systematic generation of energy optimal networks. *AIChE Journal*, 24(4), 633–642. | — | E2, _shared/cross-cutting |
| J51 | Papoulias, S. A. & Grossmann, I. E. (1983). A structural optimization approach in process synthesis — II. Heat recovery networks. *Computers & Chemical Engineering*, 7(6), 707–721. | 10.1016/0098-1354(83)85023-6 | 07 §5; E1 (行内) |
| J52 | Yee, T. F. & Grossmann, I. E. (1990). Simultaneous optimization models for heat integration — II. Heat exchanger network synthesis. *Computers & Chemical Engineering*, 14(10), 1165–1184. | 10.1016/0098-1354(90)85010-8 | 07 §5 |

### 2.10 优化理论 / 机器学习

| # | 引用 | 说明 | 引用文件 |
|---|------|------|----------|
| J54 | Mavrotas, G. (2009). Effective implementation of the ε-constraint method in multi-objective mathematical programming problems. *Applied Mathematics and Computation*, 213(2), 455–465. | 10.1016/j.amc.2009.03.037 | 02 §3 |
| J55 | Marquant, J. F., Evins, R., Bollinger, L. A., & Carmeliet, J. (2017). A holarchic approach for multi-scale distributed energy system optimisation. *Applied Energy*, 208, 935–953. | 10.1016/j.apenergy.2017.09.057 | 04 §4.2; D4; X4 §5; INSIGHTS.md |
| J56 | Kotzur, L., Markewitz, P., Robinius, M., & Stolten, D. (2018). Time series aggregation for energy system design: Modeling seasonal storage. *Applied Energy*, 213, 123–135. | 10.1016/j.apenergy.2018.01.023 | 04 §4.2 |
| J57 | Hoffmann, M., Kotzur, L., Stolten, D., & Robinius, M. (2020). A review on time series aggregation methods for energy system models. *Energies*, 13(3), 641. | 10.3390/en13030641 | 04 §4.2 |
| J66 | Guo, T., Li, Y., & Wang, S. (2024). Novel multi-level optimization of district heating systems: Managing spatial scale and equipment portfolio design. *Energy and Buildings*, 317, 114395. | 10.1016/j.enbuild.2024.114395 | 12 §2.1, §7.2 |
| J67 | Jing, R., Wang, M., Zhang, Z., & Zhao, Y. (2019). Distributed or centralized? Designing district-level urban energy systems by a hierarchical approach considering demand uncertainties. *Applied Energy*, 252, 113424. | 10.1016/j.apenergy.2019.113424 | 12 §6.3, §7.3 |
| J68 | Allman, A., Daoutidis, P., Arnold, W. A., & Cussler, E. L. (2019). DeCODe: a community-based algorithm for generating high-quality decompositions of optimization problems. *Optimization and Engineering*, 20(4), 1067–1084. | 10.1007/s11081-019-09450-5 | 12 §7.2 |
| J58 | Bartlett, P. L., Harvey, N., Liaw, C., & Mehrabian, A. (2019). Nearly-tight VC-dimension and pseudodimension bounds for piecewise linear neural networks. *Journal of Machine Learning Research*, 20(63). | VC 维上界 O(W·L·log W) | 05 §4.1 |
| J59 | Bartlett, P. L., Foster, D. J., & Telgarsky, M. (2017). Spectrally-normalized margin bounds for neural networks. *Advances in Neural Information Processing Systems*, 30. | 谱归一 margin bound | 05 §4.2 |
| J60 | Remer, D. S. & Chai, L. H. (1990). Design cost factors for scaling-up engineering equipment. *Chemical Engineering Progress*, 86(8), 77–82. | 规模因子 | H1 |
| J61 | Clark, R.-J., Mehrabadi, A., & Farid, M. (2022). Experimental screening of salt hydrates for thermochemical energy storage for building heating application. *Journal of Energy Storage*, 51, 104415. | 10.1016/j.est.2022.104415 | 07 §4.2 |
| J69 | Goemans, M. X., & Myung, Y. S. (1993). A catalog of Steiner tree formulations. *Networks*, 23(1), 19–28. | 10.1002/net.3230230104 | 13 §3.2 |
| J70 | Ankerst, M., Breunig, M. M., Kriegel, H. P., & Sander, J. (1999). OPTICS: Ordering points to identify the clustering structure. *ACM SIGMOD Record*, 28(2), 49–60. | 10.1145/304181.304187 | X4 §2.1 |
| J71 | Jafari-Marandi, R., Hu, M., & Omitaomu, O. A. (2016). A distributed decision framework for building clusters with different heterogeneity settings. *Applied Energy*, 165, 393–404. | 10.1016/j.apenergy.2015.12.088 | X4 §2.2 |
| J72 | Traag, V. A., Waltman, L., & van Eck, N. J. (2019). From Louvain to Leiden: guaranteeing well-connected communities. *Scientific Reports*, 9(1), 5233. | 10.1038/s41598-019-41695-z | X4 §2.3 |
| J74 | D'Ambrosio, C., Lodi, A., & Martello, S. (2010). Piecewise linear approximation of functions of two variables in MILP models. *Operations Research Letters*, 38(1), 39–46. | 10.1016/j.orl.2009.09.005 | 01 §1.2, X5 §2, X5 §5 |
| J75 | Geissler, B., Morsi, A., Schewe, L., & Schmidt, M. (2012). Solving power-constrained gas transportation problems using an isothermal multi-port model for gas networks. *Preprint*. | — | X3 §7 |
| J76 | Toussaint, G. T. (1980). The relative neighbourhood graph of a finite planar set. *Pattern Recognition*, 12(4), 261–268. | 10.1016/0031-3203(80)90066-7 | 15 §8 |
| J77 | Leighton, T. & Rao, S. (1999). Multicommodity max-flow min-cut theorems and their use in designing approximation algorithms. *Journal of the ACM*, 46(6), 787–832. | 10.1145/331524.331526 | 19 §6 |
| J78 | Gusfield, D. (1990). Very simple methods for all pairs network flow analysis. *SIAM Journal on Computing*, 19(1), 143–155. | 10.1137/0219009 | 19 §6 |
| J79 | Bose, P. & Smid, M. (2013). On plane geometric spanners: A survey and open problems. *Computational Geometry: Theory and Applications*, 46(7), 818–830. | 10.1016/j.comgeo.2013.04.002 | 15 §8 |

### 2.11 分类未定（算法推导行内引用）

| # | 引用 | 说明 | 引用文件 |
|---|------|------|----------|
| J65 | Montgomery, W. D. (1972). Markets in licenses and efficient pollution control programs. *Journal of Economic Theory*, 5(3), 395–418. | 10.1016/0022-0531(72)90049-X | 11 §5 引理 2 |

---

## 3. 专著与教材 / Books & Textbooks

| # | 引用 | 引用文件 |
|---|------|----------|
| B03 | Duffie, J. A. & Beckman, W. A. (2013). *Solar Engineering of Thermal Processes* (4th ed.). John Wiley & Sons. ISBN 978-0-470-87366-3. | B3, D1, F1 |
| B10 | 贺平, 孙刚, 王飞, 吴华新 (2009). *供热工程*（第 4 版）. 北京：中国建筑工业出版社. | E1, 07 §1.1 |
| B11 | Bejan, A. (2016). *Advanced Engineering Thermodynamics* (4th ed.). Wiley. | E2, _shared/cross-cutting |
| B13 | Szargut, J., Morris, D. R., & Steward, F. R. (1988). *Exergy Analysis of Thermal, Chemical, and Metallurgical Processes*. Hemisphere. | E2 |
| B16 | Kohl, A. L. & Nielsen, R. B. (1997). *Gas Purification* (5th ed.). Gulf Publishing Company. | G1, _shared/cross-cutting |
| B19 | Miettinen, K. (1999). *Nonlinear Multiobjective Optimization*. Kluwer Academic Publishers. | 02 §3–§4 |
| B20 | Ehrgott, M. (2005). *Multicriteria Optimization* (2nd ed.). Springer. | 02 §4 |
| B22 | Bonnans, J. F. & Shapiro, A. (2000). *Perturbation Analysis of Optimization Problems*. Springer. | 01 §2.3 |
| B23 | Mohri, M., Rostamizadeh, A., & Talwalkar, A. (2018). *Foundations of Machine Learning* (2nd ed.). MIT Press. | 05 §4.2 |
| B24 | Schweppe, F. C., Caramanis, M. C., Tabors, R. D., & Bohn, R. E. (1988). *Spot Pricing of Electricity*. Kluwer Academic Publishers. | C3, 06 §3.2 |
| B25 | 吴仲华 (1980s). 总能系统理论（"温度对口，梯级利用"）. [学说归属，非特定出版物] | E2, _shared/cross-cutting |
| B26 | Bertsimas, D. & Tsitsiklis, J. N. (1997). *Introduction to Linear Optimization*. Athena Scientific. | 11 §2.2（LP 强对偶性 + 影子价格解释） |

---

## 4. 报告 / Reports

### 4.1 技术报告

| # | 引用 | 引用文件 |
|---|------|----------|
| R01 | IEAGHG (2018). *Cost of CO₂ Capture in the Industrial Sector: Cement, Iron and Steel, and Oil Refineries*. Technical Report 2018/TR03. [注：cross-cutting.md 引用编号为 2018-05——可能为同一报告的不同版本或不同分册] | G1, _shared/cross-cutting |
| R02 | 中国区域电网基准线排放因子 (2019). 国家应对气候变化战略研究和国际合作中心. | B4, _shared/supply-side |
| R03 | IEA Bioenergy Task 32 (2017). Biomass Combustion and Co-firing. | B4, _shared/supply-side |
| R04 | 中国建筑节能年度发展研究报告 (2023). 清华大学建筑节能研究中心. 中国建筑工业出版社. | A2, B5 |

### 4.2 制造商 / 设计文件

| # | 引用 | 引用文件 |
|---|------|----------|
| R05 | Dongfang Turbine Co., Ltd. *D200E-16.7/538/538 型超高压 200 MW 抽凝汽轮机热平衡图*（制造厂设计文件）. | B2 |

### 4.3 中国示范工程报告

| # | 引用 | 说明 | 引用文件 |
|---|------|------|----------|
| R10 | 国家电投集团 (SPIC). 常压水箱储热累计装机容量内部统计 (2025). | TTES ~100,000 m³ | D1, _shared/storage |
| R12 | 中国科学院地质与地球物理研究所 (2016). 赤峰 468 钻孔 BTES 示范工程总结报告. | BTES 示范 | D1, _shared/storage |
| R13 | 上海鲜花港 (2015). ATES 含水层储热系统运行总结. | ATES 示范 | D1, _shared/storage |

### 4.4 数据源

| # | 引用 | 说明 | 引用文件 |
|---|------|------|----------|
| R16 | 中国建设工程造价信息网. 2024 年度市政工程造价指标——供热管道部分. | 管材单价 | H1 |
| R17 | 石油化工安装工程预算定额 (2019). 碳钢管道焊接. | 焊口单价 | H1 |

---

## 5. 学位论文 / Theses

| # | 引用 | 引用文件 |
|---|------|----------|
| T02 | Eskilson, P. (1987). *Thermal Analysis of Heat Extraction Boreholes*. PhD thesis, Lund University. | D1 |
| T03 | Hellstrom, G. (1991). *Ground Heat Storage: Thermal Analyses of Duct Storage Systems*. PhD thesis, Lund University. | D1 |

---

## 6. 软件 / 工具 / 平台 / Software & Tools

| # | 名称 | 说明 | 引用文件 |
|---|------|------|----------|
| SW01 | **CABR 建研能碳云平台** (aihvac.online) | `mteng_params.json` — 电网碳排放因子 0.5306 tCO₂/MWh、TOU 电价曲线、默认 COP 值 | B1, B2, B5, _shared/supply-side |
| SW02 | **Open-Meteo** | Free Weather API (CC-BY 4.0). https://open-meteo.com/en/docs | F1; A1 (行内), B3 (行内) |
| SW04 | **HiGHS** | LP solver with `setBasis()` warm-start API | 05 §1, §5 |

---

## 7. 内部文档 / Internal Documents

### 7.1 算法推导之间的交叉引用

| # | 引用 | 被引用文件 |
|---|------|-----------|
| I01 | 推导 01 — 分段线性化误差传播分析 | B1, C1, H1, 06 §2.2 |
| I02 | 推导 03 — 两阶段分解：投资 LP 与操作 LP 的典型日聚合逻辑 | C4, 06 §5 |
| I03 | 推导 04 — 层级管网分解的误差边界与收敛条件 | C4 |
| I04 | 推导 05 — 热启动学习与泛化界 | 09 §3 |
| I05 | 推导 06 — 水力解耦误差 | 01 §2.5, 08 §3.2 |
| I06 | 推导 07 — 供温可行性驱动的自动㶲级联 | C4, D2, E2 |
| I07 | 推导 08 — 建筑聚合线性性 | A1 (行内) |
| I08 | 推导 09 — MPC 递归可行性 | A1 (行内) |
| I09 | 推导 02 — ε-约束法非凸 Pareto 前沿可达性证明 | 11 §1.1, §1.2（全局碳排上限 ε 的定义） |
| I10 | 推导 10 — GIS 驱动候选管段生成 | C1, H1（候选段进入 LP 的路径） |
| I11 | 推导 11 — 多范式拓扑：独立图分解与共享碳约束 | A1, C1, C4, H1, 02, 03（本推导被引用文件） |
| I12 | 推导 13 — 道路网络度量上的 Steiner 树 MILP 管网拓扑选择 | 14 |
| I13 | 推导 14 — 热源站选址 MILP：zone 内多候选站址选择 | — |
| I14 | 推导 12 — 超图三层分解：百万节点城市规模 | — |

### 7.2 架构推导之间的交叉引用

| # | 引用 | 被引用文件 |
|---|------|-----------|
| I15 | D4 — 多范式分类规则引擎的热密度阈值推导 | X4 §5 |

### 7.3 跨学科推导之间的交叉引用

| # | 引用 | 被引用文件 |
|---|------|-----------|
| I16 | X4 — OPTICS 空间自动聚类、均一性指数与 Leiden 社区检测验证 | — |
| I17 | X5 — Verhelst COP 简化代价实证验证——为 algorithm/01 提供独立实证支撑 | 01 §1.2, 01 §2.6 |

### 7.4 物理推导之间的交叉引用

| # | 引用 | 被引用文件 |
|---|------|-----------|
| I09 | 推导 A1 — 1R1C 建筑热动态模型 | C4 |
| I10 | 推导 B3 — 太阳能集热器模型 | B5 |
| I11 | 推导 C1 — 管段热损 | C4 |
| I12 | 推导 C3 — 管网水力 | C4 |
| I13 | 推导 D1 — 储热能量平衡 | D2 |
| I14 | 推导 E1 — 供暖曲线 | B5 |

### 7.5 共享上下文与项目文件

| # | 引用 | 被引用文件 |
|---|------|-----------|
| I15 | `_shared/demand-side.md` — 建筑+气象公用符号与常数 | A1, A2, F1 |
| I16 | `_shared/supply-side.md` — 热源公用符号与常数 | B1–B5 |
| I17 | `_shared/network-transport.md` — 管网公用符号与常数 | C1, C2, C3, C4, H1 |
| I18 | `_shared/storage.md` — 储热公用符号与常数 | D1, D2 |
| I19 | `_shared/cross-cutting.md` — 跨领域常数 | D2, E1, E2, G1, H1 |
| I20 | CLAUDE.md — 技术目录与设计决策 | 多文件 (行内) |
| I21 | DECISIONS.md D23 — n 参数处理 | E1 |
| I22 | `config/default.json` | 01 §2.5 |
| I23 | `config/small_city_clean.json` | 01 §2.5 |
| I24 | `config/southern_new_build.json` | 01 §2.5, 06 §2.2 |

---

## 8. 统计摘要

| 类别 | 数量 |
|------|------|
| 国家标准 GB / GB/T | 8 |
| 行业标准 JGJ | 1 |
| 行业标准 CJJ / CJJ/T | 2 |
| 国际标准 ISO / EN | 2 |
| 其他标准 | 2 |
| **标准小计** | **15** |
| 期刊论文 | 61 |
| 专著教材 | 12 |
| 技术/政府/制造商报告 | 10 |
| 学位论文 | 2 |
| 软件/平台 | 3 |
| 内部文档 | 32 |
| **总计** | **131** |

---

## 9. 已知引用不一致项（待协调）

> **标记说明**: 2026-06-16 Scopus + 超星 验证后，18 条期刊引用无法验证。J05/J33/J40 三条有影响的未验证引用已于 2026-06-16 替换为可验证文献。详见 `docs/derivations/reference/verification-report.md`。

| # | 问题 | 状态 | 详情 |
|---|------|------|------|
| 1 | **Beiron et al. 卷/页号冲突** | ✅ 已解决 (2026-06-16) | J12 → Energy 202:117696 (2020)；J13 → IJGGC 129:103973 (2023)；cross-cutting/supply-side/B4 统一为 J13。三卷号均为错误元数据——实际仅 2 篇 Beiron 论文而非 3 篇 |
| 2 | **IEAGHG 报告编号** | ✅ 已解决 (2026-06-16) | 统一为 Technical Report 2018/TR03。cross-cutting 原使用 2018-05 系不同编号约定 |
| 3 | **Verhelst et al. (2012) 期刊** | ✅ 已解决 (2026-06-16) | J02 → EnBuild 45:43–53（Scopus 验证）；supply-side 原引 Energy Convers. Manage. 为错误归因——仅有一篇 Verhelst 2012 论文 |
| 4 | **N'Tsoukpoe et al. 多年混用** | ✅ 已解决 (2026-06-16) | J37→Appl Energy 124:1–16 (2014)；J38 已删除（零引用）；J39→Appl Therm Eng 75:513–531 (2015)。剩余 3 篇 N'Tsoukpoe 均在不同年份（2009/2014/2015），无需 a/b/c/d 后缀 |

---

> **维护约定**：新增推导时，其 §7 参考文献应同步追加到本文对应分类。新增引用键与 `ref/literature/analysis/05-report-citations.md` 保持一致。引用格式：期刊论文附 DOI，标准附标准号，专著附版本和出版社。
