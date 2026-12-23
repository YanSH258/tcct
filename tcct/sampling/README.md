# Sampling

## 最远点采样 `tcct sampling fps`

在一个空目录中运行下列示例。输入每行一个候选，CSV 需要表头，NPY 为二维实数矩阵。
默认使用全部数值特征，含 ID、能量标签等无关列时请显式选列。

```bash
printf 'id,phase,x,y\na,A,0,0\nb,A,1,0\nc,B,9,0\nd,B,10,0\n' > features.csv
tcct sampling fps features.csv -n 2 --columns x,y -o basic
printf 'x,y\n0,0\n' > train.csv
tcct sampling fps features.csv -n 2 --columns x,y --reference train.csv -o extra
```

basic 选择行 0、3，extra 以已有的 (0,0) 为起点，选择 3、1（第二步并列取靠前行）。
`--reference` 只提供初始覆盖，不导出参考行。参考和候选须使用相同格式和特征定义；
CSV 按列名对齐，NPY 按列序对齐。用外部 SOAP、NEP、DeepMD 等特征时先得到每帧同维向量。
`--structures pool.extxyz` 可供矩阵输入同步提取结构，按行对应，仅核对帧数。

### 直接使用轨迹

```bash
tcct sampling fps pool.extxyz -n 20 --descriptor pairs --cutoff 5 --bins 50 -o pairs
tcct sampling fps pool.extxyz -n 20 --descriptor soap --seed 42 -o soap
```

* 默认 auto 根据扩展名识别 CSV/NPY，其余按 ASE 结构读取。pairs 需安装
  `pip install 'tcct[structure]'`。向量包括元素比例和各元素对的等宽距离直方图，
  统计截断内有向邻居（含周期像），按原子数归一化。未做球壳体积归一化。
* SOAP 另装 `pip install 'tcct[soap]'`，源码环境用 `uv sync --extra structure --extra soap`。
  使用 DScribe，n_max=l_max=4，average=inner，默认 cutoff 为 5 Å。候选与参考共享
  元素通道，SOAP 要求相同 PBC。描述符聚合会丢失局域细节，距离不代表势函数误差。
* 欧氏距离，默认不缩放。`--scale standard` 用候选各列均值和总体标准差统一变换，
  常数列除数为 1。默认首点离质心最远，`--seed` 指定随机首点，与参考集互斥。
  后续最大化到已选集的最近距离，等距优先输入靠前者。不会重复选同一行；
  特征重复时仍按指定数量选取，可得到零距离。候选和描述符驻留内存，不建立全距离矩阵。

## 分层采样 `tcct sampling stratified-fps`

沿用上面的 features.csv，或将分组放入独立的等长 CSV。外部分组表严格按行对应，
不按 ID 连接。NPY/轨迹输入必须提供 --metadata。多列用逗号分隔，如
`--group phase,temperature`。分组值按去掉首尾空格后的字符串组合，不能缺失。

```bash
tcct sampling stratified-fps features.csv --group phase --columns x,y -n 2 -o balanced
printf 'phase,quota\nA,1\nB,2\n' > quotas.csv
tcct sampling stratified-fps features.csv --group phase --columns x,y -n 3 --allocation custom --quotas quotas.csv -o fixed
```

balanced 每组选择 1 行；fixed 分别选择 1、2 行。默认输出 stratified_results。
与普通 FPS 共用特征、标准化和首点参数。先全局标准化（如启用），再按首次出现顺序
逐组独立选点。group_statistics.csv 列出各组容量、实际配额和组内覆盖半径。
选择记录中的距离与半径也只在该组内计算。未采样组半径为空。

* 默认每组先留 1 行，可用 --min-per-group 调整，容量不足的组全部保留。
  总预算不足时明确报错，允许跳过部分组时用 `--min-per-group 0`。
* 剩余预算按原组大小的平方根（sqrt，默认）、等权（equal）或原组大小
  （proportional）分配。满额组退出后重新分摊，最后按最大小数余数补齐，
  并列按组首次出现顺序。纯比例分配可配合下限 0。
* custom 配额文件须包含所有分组字段以及整数 quota，每组恰好一行，遵守容量与下限，
  合计须等于 -n。配额即最终数量。

### 输出

默认新建 sampling_results（可用 -o 更改，拒绝覆盖）。selected_indices.txt 按选择顺序
列出从 0 开始的行号；selected.npy 保存缩放前的选中特征。有结构时另存 selected.extxyz。
selection_order.csv 的 distance_before 是加入前的最近距离（无锚点的首点留空），
radius_after 是加入后最大最近距离。summary.json 记录输入、参数和数量。
