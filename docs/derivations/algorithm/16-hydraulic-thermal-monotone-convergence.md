# 16 -- 热工-水力序贯反馈的单调收敛性

> 与推导体系的关系：填补推导 06（水力解耦误差分析）§4 的形式化缺口。06 以拥塞传播引理和经验论证给出 1-2 轮收敛的工程判断，但未以可行域单调性严格证明有限终止。本推导补全此证明。压损方程 $\Delta P = R f^2$ 的物理基础来自 C2（Darcy-Weisbach），符号体系沿用 06 §1。

## 1. 问题陈述

序贯解耦迭代（thermal LP → hydraulic check → flow limit feedback → re-solve）是否在有限轮内终止？终止解是否水力可行？推导 06 §4 依赖两个前提：(a) 拥塞管段-时段对数量有限故迭代有限——正确但缺严格界；(b) 第一轮已暴露全部拥塞——对含环网可能不成立（拥塞可在并联路由间传播）。本节以可行域单调收缩 + 有限边集的基数递增论证，给出严格终止界。

## 2. 定义

管网为有向图 $G = (V, E)$，$|E| = M$，时段 $t \in \{1, \dots, T\}$。

**第 $k$ 轮热调度 LP** $P_k$（$k \geq 0$）：决策变量含热源出力、储热充放、管段传输热功率 $f_e(t) \geq 0$（$e \in E$）。$\mathcal{F}_k$ 为 $P_k$ 的可行域——包含热平衡、容量、储热动态、管段传热容量，以及前 $k$ 轮反馈引入的流量上限约束集。$\mathcal{F}_0$ 为初始热调度 LP 的可行域（无水力约束）。

**水力校核**：对 $P_k$ 的最优解 $f_e^{(k)}(t)$，计算压损

$$\Delta P_e(t) = R_e \cdot [f_e^{(k)}(t)]^2$$

其中 $R_e = 8\lambda L_e / (\pi^2 \rho D_e^5) \cdot (c_p \Delta T)^{-2}$ 为等效阻力系数（将热功率流 $f$ 映射至压降 $\Delta P$，质量流量到热功率的转换因子已吸收进 $R_e$，详见 C2 与 06 §1）。

**水力可行流量上限**：

$$f_e^{\max} = \sqrt{\Delta P_{\text{allowable}} \;/\; R_e} \tag{1}$$

$f_e^{\max}$ 仅取决于管段物理参数和 $\Delta P_{\text{allowable}}$，不依赖于 $t$。

**拥塞判定**：若 $\exists t$ 使得 $\Delta P_e(t) > \Delta P_{\text{allowable}}$，则管段 $e$ 水力拥塞。等价条件：$f_e^{(k)}(t) > f_e^{\max}$。

## 3. 反馈规则

第 $k$ 轮拥塞管段集：

$$C_k = \{ e \in E : \exists t,\; f_e^{(k)}(t) > f_e^{\max} \}$$

若 $C_k = \emptyset$，终止。否则构造 $P_{k+1}$：对每条 $e \in C_k$，加入约束

$$f_e(t) \leq f_e^{\max}, \quad \forall t \in T$$

即 $\mathcal{F}_{k+1} = \mathcal{F}_k \cap \{ f : f_e(t) \leq f_e^{\max},\; \forall e \in C_k,\; \forall t \}$。

注：反馈对拥塞管段的**全部时段**同时施加流量上限，而非仅拥塞时段。理由：(a) 峰值拥塞的管段在非峰值时段流量本已低于 $f_e^{\max}$，全时段限流无额外约束力；(b) 全时段限流保证每条管段至多被限一次，使终止界收紧至 $|E|$。

## 4. 引理 1（可行域单调收缩）

**陈述**：$\mathcal{F}_{k+1} \subseteq \mathcal{F}_k$ 对所有 $k \geq 0$ 成立。若 $C_k \neq \emptyset$，则为真子集。

**证明**：由构造 $\mathcal{F}_{k+1} = \mathcal{F}_k \cap \mathcal{H}_k$，其中 $\mathcal{H}_k$ 是闭半空间的有限交。$\mathcal{F}_{k+1} \subseteq \mathcal{F}_k$ 平凡。若 $C_k \neq \emptyset$，存在 $e \in C_k$ 和 $t$ 使 $f_e^{(k)}(t) > f_e^{\max}$，即 $f^{(k)} \in \mathcal{F}_k$ 但 $f^{(k)} \notin \mathcal{F}_{k+1}$，故 $\mathcal{F}_{k+1} \subset \mathcal{F}_k$。$\square$

**推论**（目标值单调非降）：$z_0^* \leq z_1^* \leq z_2^* \leq \cdots$，其中 $z_k^* = \min \{ C_{\text{thermal}}(x) : (x, f) \in \mathcal{F}_k \}$。增量 $\Delta z_k = z_{k+1}^* - z_k^*$ 即第 $k$ 轮拥塞的边际成本（推导 06 §3.2 以对偶变量量化）。

## 5. 引理 2（有限终止）

**陈述**：若 $P_0$ 可行，序贯迭代在至多 $M = |E|$ 轮内终止。

**证明**：定义第 $k$ 轮开始时已被限流的管段集 $B_k = \bigcup_{j=0}^{k-1} C_j$（$B_0 = \emptyset$）。对任意 $e \in B_k$，$\mathcal{F}_k$ 包含约束 $f_e(t) \leq f_e^{\max}$（$\forall t$），故 $f_e^{(k)}(t) \leq f_e^{\max}$（$\forall t$），从而 $\Delta P_e(f_e^{(k)}(t)) \leq R_e \cdot (f_e^{\max})^2 = \Delta P_{\text{allowable}}$。因此 $e \notin C_k$。

这意味着 $C_k \cap B_k = \emptyset$，即 $C_k \subseteq E \setminus B_k$。每轮新发现的拥塞管段必不在已限流集中。

若非终止轮 $C_k \neq \emptyset$，则 $|B_{k+1}| = |B_k \cup C_k| = |B_k| + |C_k| \geq |B_k| + 1$。由于 $B_k \subseteq E$ 且 $|E| = M$，$|B_k| \leq M$ 对所有 $k$ 成立。若迭代至第 $M+1$ 轮，则 $|B_{M+1}| \geq M+1 > |E|$，矛盾。故至多 $M$ 轮终止。$\square$

**界紧性**：可构造链状依赖算例使每轮恰好拥塞一条新管段（限 $e_1$ → 流量转移至 $e_2$ → 拥塞 $e_2$ → …），逐段级联达到 $M$ 轮上界。但此构造在物理管网中极少出现——DH 管网的分支结构使并联替代路由有限，拥塞无法沿链状传播。

## 6. 推论（水力可行解的有限可达性）

**陈述**：若 $P_0$ 可行且 $\Delta P_{\text{allowable}} > 0$，序贯迭代终止于水力可行解 $(x^{(K)}, f^{(K)})$，$K \leq M$，满足：

1. 热力可行性：$(x^{(K)}, f^{(K)}) \in \mathcal{F}_K$。
2. 水力可行性：$\Delta P_e(f_e^{(K)}(t)) \leq \Delta P_{\text{allowable}},\; \forall e \in E,\; \forall t \in T$。

**证明**：由引理 2，存在 $K \leq M$ 使 $C_K = \emptyset$。由 $C_K$ 定义，$\forall e, t$ 有 $f_e^{(K)}(t) \leq f_e^{\max}$。由 $\Delta P_e(f) = R_e f^2$ 在 $f \geq 0$ 上的单调递增性，得 $\Delta P_e(f_e^{(K)}(t)) \leq \Delta P_{\text{allowable}}$。注意管段流量 $f_e(t) \geq 0$ 在热调度 LP 中为非负变量。$\square$

**不可行情形**：若某轮 $P_k$ 因流量上限过紧变得不可行，表明当前管网拓扑无法仅通过流量重分配满足水力约束——需管径升级或拓扑改造，属投资 LP 层面问题。此诊断信号本身即有用反馈。

## 7. 与推导 06 的衔接

06 §4 的启发式论证在此被形式化：06 的两个引理（拥塞传播方向、树状网一轮收敛）解释**为何实践中 1-2 轮收敛**——树状子网无替代路由故 $C_1$ 已是全部拥塞边，环状子网的拥塞传播限于并联路由对；本推导的引理 1-2 证明**最坏情况下 $\leq |E|$ 轮必然终止**。两者互补：06 给工程快速收敛理由，16 给形式化终止保证。对典型主网 $M = 6$–$10$，最坏界 $\leq 10$ 轮，实践 $1$–$2$ 轮。

---

*本推导用于竞赛报告附录 A.16。约束增量添加可由 `add_network_constraints`（约束工厂 #4）实现——每轮向已有 Pyomo 模型追加 $f_e(t) \leq f_e^{\max}$ 约束，无需重建模型。*
