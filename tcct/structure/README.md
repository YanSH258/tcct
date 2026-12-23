# structure

支持周期结构转换、几何检查和[构型去重](../../examples/symmetry_and_sampling.md)。pymatgen 负责展开 CIF 空间群，ASE/dpdata
负责读取和输出 CIF、Extended XYZ、VASP POSCAR 或 ABACUS STRU。

## `tcct structure convert INPUT --to FORMAT`

- 输入：单结构 CIF、POSCAR，或包含完整 `Lattice` 和 `pbc` 的 Extended XYZ。
  文件名无法识别时可用 `--from cif|poscar|extxyz` 明确指定。普通 XYZ 没有周期晶胞，
  不能用于这里的周期结构转换。
- `--to cif`：输出 `<文件名>.cif`。
- `--to xyz`：输出 `<文件名>.xyz`，实际内容为包含 `Lattice` 和 `pbc` 的
  Extended XYZ。
- `--to poscar`：输出 `<文件名>.vasp`，采用 VASP POSCAR 格式和分数坐标。
- `--to stru`：输出 `<文件名>.STRU`。默认从 `ABACUS_PP_PATH` 按
  `element.json` 查找赝势；没有映射文件时只接受每个元素唯一匹配的 `.upf`。
- `--basis lcao`：除赝势外，从 `ABACUS_ORB_PATH` 查找配套 `.orb`；默认 `pw`
  不写 `NUMERICAL_ORBITAL`。
- `--pp-dir` / `--orb-dir`：临时切换资源库，不修改全局配置。
- STRU 默认直接写入赝势和轨道的绝对路径，不创建软链接，也不生成 `INPUT`。
- `--output/-o`：覆盖默认输出文件名。已有文件不会覆盖。
- 默认只打印输出路径和校验摘要；`--json` 输出完整校验、赝势和轨道文件记录。

每次转换完成后都会重新读取输出，核对元素、原子数、PBC、晶格度量、体积和分数坐标。
多帧输入、部分占位 CIF、缺失/歧义赝势以及回读不一致都会以非零退出码停止。

```bash
tcct structure convert Al.cif --to xyz
tcct structure convert Al.cif --to poscar --output POSCAR
tcct structure convert Al.cif --to stru --output STRU
tcct structure convert Al.cif --to stru --basis lcao
tcct structure convert POSCAR --to xyz
tcct structure convert frame.extxyz --to stru
```

格式转换不会判断某套赝势是否适合具体研究。续接已有计算或机器学习数据时，应使用原项目
完全相同的赝势文件；使用 `--json` 可记录文件名和 SHA-256。

## `tcct structure symmetry-dedup SOURCE`

安装 `pip install 'tcct[structure]'`。输入单帧、轨迹或目录。目录按文件名递归读取
CIF、POSCAR、CONTCAR、.vasp、.xyz、.extxyz，自动排除指定母结构，可用
`--pattern '**/*.cif'` 限定。所有输入须为三维周期有序晶体，元素身份明确。

```bash
tcct structure symmetry-dedup pool.xyz --parent parent.cif -o occupied
tcct structure symmetry-dedup pool.xyz --parent parent.cif --mode geometry --merge-species Al,Ni -o merged
tcct structure symmetry-dedup relaxed/ --mode structure --ltol 0.1 --stol 0.2 --angle-tol 3 -o relaxed_groups
```

* 默认 occupation 用母结构的空间群操作生成位点置换，保留元素身份。母结构须包含全部可占位点，
  与候选共用晶胞基矢和原点。允许原子重排、跨周期、取代和空位。按周期最短距离映射，
  无匹配、多义、位点冲突均终止并指出问题帧。空间群容差 `--symprec 0.001` Å，
  映射半径 `--site-tol 0.1` Å。geometry 只合并指定元素的占位标签，母结构对称群不变。
* structure 用 pymatgen StructureMatcher 逐个与各组首帧比对，首个匹配者优先。
  不缩放体积、不化原胞、不扩胞。默认相对长度容差 0.2、按每原子平均体积立方根
  归一化的距离容差 0.3、角容差 5°。近似分组可能依赖顺序，不能据此推断母构型身份。
* 不考虑自旋、约束、外场或表面朝向，部分周期体系不支持。比较几何时请自行核实能量标签的适用性。

默认新建 symmetry_results，拒绝覆盖。unique.extxyz 按组保留首帧，mapping.csv 的
source/frame 对应输入，group 对应输出帧（均从 0 起），representative 标记首帧。
input_count 为组内实际帧数，orbit_size 为母对称群产生的不同排布数（structure 下留空）。
summary.json 记录参数与数量，基于母结构时 site_orbits.csv 还提供各位点的等价代表。

## `tcct structure check-geometry [INPUT]`

只读检查 `d < ratio × (r_cov_i + r_cov_j)`，默认 ratio=0.7。沿用表面催化项目
geometry_filter.py 的 ASE 邻居表判据，包括周期自身镜像，遵循输入 PBC。
普通 XYZ 按非周期结构检查；几何通过不代表能量稳定。

- 输入默认当前目录，支持 ASE 可读的单帧/多帧文件；目录递归发现
  `.xyz/.extxyz/.cif/.vasp`、`POSCAR/CONTCAR`。
- `--pattern` 指定目录 glob，`--format` 指定 ASE 格式；CIF 复用现有 pymatgen
  空间群展开读取器。依赖：`pip install 'tcct[structure]'`。
- `--ratio` 必须为有限正数。`--output/-o` 默认当前目录 `geometry_check.json`，拒绝覆盖。
- JSON 记录源文件、帧号、原子数、PBC、异常原子对、周期像偏移、距离和阈值（Å）。
  帧号和原子索引从 0 开始。不修改输入；读取失败不生成部分报告。
- 退出码：0 全部通过，1 参数/读写错误，2 发现过近原子。

```bash
tcct structure check-geometry trajectory.xyz
tcct structure check-geometry structures/ --ratio 0.7
tcct structure check-geometry structures/ --pattern '**/*.extxyz' -o audit.json
```
