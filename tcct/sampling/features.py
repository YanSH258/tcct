"""Load aligned numeric features or fixed-width frame descriptors."""
import csv

import numpy as np


def names(value):
    fields = [s.strip() for s in value.split(",")]
    if not all(fields) or len(set(fields)) != len(fields):
        raise ValueError("列名不可为空或重复")
    return fields


def table(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames
        if not fields or len(set(fields)) != len(fields) or not all(fields):
            raise ValueError(f"{path}: 需要唯一非空 CSV 表头")
        rows = list(reader)
        if not rows or any(None in r or None in r.values() for r in rows):
            raise ValueError(f"{path}: 空表或 CSV 行宽不一致")
        return fields, rows


def read_frames(path):
    from ase.io import read

    frames = read(path, index=":")
    if not frames or any(not len(a) or not np.isfinite(a.positions).all()
                         or not np.isfinite(a.cell.array).all()
                         or np.linalg.matrix_rank(a.cell.array) < sum(a.pbc) for a in frames):
        raise ValueError(f"{path}: 无帧、空结构或无效坐标/晶胞")
    return frames


def describe(frames, descriptor, cutoff, bins):
    if not np.isfinite(cutoff) or cutoff <= 0 or bins < 1:
        raise ValueError("cutoff 与 bins 必须为正")
    species = sorted({s for a in frames for s in a.get_chemical_symbols()})
    if descriptor == "soap":
        from dscribe.descriptors import SOAP

        if any(not np.array_equal(a.pbc, frames[0].pbc) for a in frames):
            raise ValueError("SOAP 需要一致的周期边界")
        soap = SOAP(species=species, periodic=bool(frames[0].pbc.any()), r_cut=cutoff,
                    n_max=4, l_max=4, average="inner")
        return np.vstack([soap.create(a) for a in frames]), species
    if descriptor != "pairs":
        raise ValueError("descriptor 应为 pairs 或 soap")
    from ase.neighborlist import neighbor_list

    code = {s: i for i, s in enumerate(species)}
    width = len(species)
    result = []
    for atoms in frames:
        types = np.array([code[s] for s in atoms.get_chemical_symbols()])
        i, j, d = neighbor_list("ijd", atoms, cutoff)
        lo, hi = np.minimum(types[i], types[j]), np.maximum(types[i], types[j])
        channels = hi * (hi + 1) // 2 + lo
        index = channels * bins + np.minimum((d / cutoff * bins).astype(int), bins - 1)
        hist = np.bincount(index, minlength=bins * width * (width + 1) // 2)
        result.append(np.r_[np.bincount(types, minlength=width), hist] / len(atoms))
    return np.asarray(result), species


def load(source, reference, columns, exclude, descriptor, cutoff, bins, structures):
    paths = [source] if reference is None else [source, reference]
    frames, rows = None, None
    meta = {}
    suffix = source.suffix.lower()
    if suffix in {".npy", ".csv"}:
        if descriptor != "auto" or any(p.suffix.lower() != suffix for p in paths):
            raise ValueError("矩阵输入使用 auto，参考文件须同格式")
        arrays = []
        if suffix == ".csv":
            fields, rows = table(source)
            cols = names(columns) if columns else [c for c in fields if c not in exclude]
            if not cols or set(cols).intersection(exclude):
                raise ValueError("请指定非分组的数值特征列")
            meta["columns"] = cols
            for path in paths:
                data = rows if path == source else table(path)[1]
                try:
                    arrays.append(np.asarray([[r[c] for c in cols] for r in data], dtype=float))
                except (ValueError, KeyError) as exc:
                    raise ValueError(f"{path}: 检查 --columns 数值列 {exc}") from exc
        else:
            if columns:
                raise ValueError("--columns 仅适用于 CSV")
            for path in paths:
                x = np.load(path, allow_pickle=False)
                if x.dtype.kind not in "iuf":
                    raise ValueError("需要实数 NPY 矩阵")
                arrays.append(x.astype(float, copy=False))
        if structures:
            frames = read_frames(structures)
            if len(frames) != len(arrays[0]):
                raise ValueError("结构帧数与特征行数不同")
    else:
        if columns or structures:
            raise ValueError("结构输入不接受 --columns 或 --structures")
        frames = read_frames(source)
        ref = read_frames(reference) if reference else []
        kind = "pairs" if descriptor == "auto" else descriptor
        matrix, species = describe(frames + ref, kind, cutoff, bins)
        meta.update(descriptor=kind, species=species, cutoff=cutoff, bins=bins)
        arrays = [matrix[:len(frames)]]
        if ref:
            arrays.append(matrix[len(frames):])
    for x in arrays:
        if x.ndim != 2 or not all(x.shape) or not np.isfinite(x).all():
            raise ValueError("特征须为非空有限二维矩阵")
    if arrays[-1].shape[1] != arrays[0].shape[1]:
        raise ValueError("参考集和候选集特征维度不同")
    return arrays[0], arrays[1] if reference else None, rows, frames, meta
