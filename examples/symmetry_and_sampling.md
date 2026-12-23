# 从合金占位到代表结构采样

在仓库根目录运行 `uv sync --inexact --extra structure`，用
`uv run --no-sync bash` 进入环境，在一个新建的空目录执行下列命令。
本例使用 ASE 生成理想晶体，不需要计算能量、训练模型或连接集群。
各命令拒绝覆盖输出，重复运行时换用新目录。

## 1. 生成 28 种 Cu₆Ni₂ 占位，按母结构去重

```bash
python - <<'PY'
from itertools import combinations
from ase.build import bulk
from ase.io import write
parent = bulk("Cu") * (2, 2, 2)
write("parent.cif", parent)
pool = []
for i, j in combinations(range(len(parent)), 2):
    a = parent.copy()
    a[i].symbol = a[j].symbol = "Ni"
    a.info["source_id"] = len(pool)
    pool.append(a)
write("pool.extxyz", pool)
PY
tcct structure symmetry-dedup pool.extxyz --parent parent.cif -o orbit
tcct sampling fps orbit/unique.extxyz -n 2 --descriptor pairs -o sampled
```

母结构为 8 个位点的面心立方 Cu 超胞，两处 Ni 取代共 28 种组合。
检查 `orbit/mapping.csv`，实际应有两组，代表帧为 0 和 6，各自覆盖 24 和 4 个输入。
这里遍历了全部组合，因此组内帧数恰好等于轨道大小。若仅输入部分排布，二者一般不同。
`sampled/selected_indices.txt` 是相对于 unique.extxyz 的编号，回溯原始输入可用
mapping.csv 的 group 和 representative，或本例保留的 source_id。

## 2. 从一批带标签的结构中按组成分层

在同一目录生成含不同 Ni 数量的结构。实际项目可替换为按帧对齐的轨迹和元数据表。

```bash
python - <<'PY'
import csv
from itertools import combinations
from ase.io import read, write
parent = read("parent.cif")
frames = []
with open("metadata.csv", "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["n_Ni", "source_id"])
    for n in (2, 3, 4):
        for sites in combinations(range(len(parent)), n):
            a = parent.copy()
            for i in sites:
                a[i].symbol = "Ni"
            a.info["source_id"] = len(frames)
            writer.writerow([n, len(frames)])
            frames.append(a)
write("alloy.extxyz", frames)
PY
tcct sampling stratified-fps alloy.extxyz --metadata metadata.csv --group n_Ni --allocation equal -n 6 -o by_count
cat by_count/group_statistics.csv
```

各组有 28、56、70 个候选，均选 2 个。可在 selected.extxyz 中核对 source_id。
如需先去重，应对去重后的轨迹重新对齐元数据。FPS 只优化特征空间覆盖，不能证明对称不等价。

## 3. 以已选结构为参考集

```bash
tcct sampling fps alloy.extxyz --reference by_count/selected.extxyz --descriptor pairs -n 1 -o supplement
cat supplement/selection_order.csv
```

本例沿用 pairs 描述符，补选 1 帧后 radius_after 为 0，所有特征都得到覆盖。
参考集参与距离初始化，候选行不会因来源编号相同而自动剔除。
若 distance_before 降到零，表示特征已被覆盖；要求严格排除历史样本时请预先移除对应行。

这个理想小晶胞还适合检查描述符的局限。使用可选 SOAP 的默认平均方式时，同成分
不同排布的特征差异可能接近浮点噪声。请结合距离量级和实际结构判断是否需要换用其他描述符。
更多选项见 [Structure](../tcct/structure/README.md) 和 [Sampling](../tcct/sampling/README.md)。
