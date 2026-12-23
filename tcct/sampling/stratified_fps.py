"""Capacity-constrained group quotas followed by independent FPS."""
import json
from pathlib import Path
from typing import Optional

import numpy as np
import typer

from .features import load, names, table
from .fps import save, scale_features, select


def allocate(sizes, total, method, minimum):
    """Reserve lower bounds, saturate small groups, then use largest remainders."""
    sizes = np.asarray(sizes, dtype=int)
    quota = np.minimum(sizes, minimum)
    if total < quota.sum() or total > sizes.sum():
        raise ValueError("总数不足以满足每组下限或超过候选总数")
    if method not in {"equal", "sqrt", "proportional"}:
        raise ValueError("allocation 应为 equal、sqrt、proportional 或 custom")
    weights = sizes.astype(float) ** {"equal": 0, "sqrt": 0.5, "proportional": 1}[method]
    while quota.sum() < total:
        active = np.flatnonzero(quota < sizes)
        remaining = total - quota.sum()
        shares = remaining * weights[active] / weights[active].sum()
        full = shares >= sizes[active] - quota[active]
        if full.any():
            quota[active[full]] = sizes[active[full]]
            continue
        base = np.floor(shares).astype(int)
        quota[active] += base
        order = np.argsort(base - shares, kind="stable")
        quota[active[order[:total - quota.sum()]]] += 1
    return quota


def label(row, fields):
    key = tuple(row[c].strip() for c in fields)
    if not all(key):
        raise ValueError("分组字段不可为空")
    return key


def custom_quotas(path, fields, groups, total, minimum):
    if path is None or "quota" in fields:
        raise ValueError("custom 需要 --quotas CSV，quota 列保留给配额")
    quotas = {}
    for row in table(path)[1]:
        key = label(row, fields)
        if key in quotas:
            raise ValueError(f"重复配额 {key}")
        quotas[key] = int(row["quota"])
    if set(quotas) != set(groups) or sum(quotas.values()) != total:
        raise ValueError("配额分组或总数不匹配")
    for key, entries in groups.items():
        if not min(minimum, len(entries)) <= quotas[key] <= len(entries):
            raise ValueError(f"组 {key} 配额越界")
    return [quotas[key] for key in groups]


def stratified_fps(
    source: Path = typer.Argument(Path("features.csv"), help="CSV、NPY 或 ASE 轨迹"),
    number: int = typer.Option(..., "--number", "-n", min=1, help="总采样数"),
    columns: str = typer.Option("", help="CSV 特征列，逗号分隔"),
    structures: Optional[Path] = typer.Option(None, help="按矩阵行对齐的轨迹"),
    descriptor: str = typer.Option("auto", help="auto / pairs / soap"),
    cutoff: float = typer.Option(5.0, help="结构描述符截断半径 Å"),
    bins: int = typer.Option(50, help="pairs 每种原子对的分箱数"),
    scale: str = typer.Option("none", help="none 或 standard"),
    seed: Optional[int] = typer.Option(None, min=0, help="随机首点种子，默认选离质心最远点"),
    group: str = typer.Option(..., help="一个或多个分组列，逗号分隔"),
    metadata: Optional[Path] = typer.Option(None, help="按行对齐的分组 CSV"),
    allocation: str = typer.Option("sqrt", help="sqrt / equal / proportional / custom"),
    min_per_group: int = typer.Option(1, min=0, help="每组优先保留数量，上限为该组容量"),
    quotas: Optional[Path] = typer.Option(None, help="custom 的分组列与 quota CSV"),
    output: Path = typer.Option(Path("stratified_results"), "--output", "-o"),
):
    """按 CSV 列分层，分配配额后逐组 FPS，另存 group_statistics.csv。

    示例：tcct sampling stratified-fps features.csv --group phase -n 20
    """
    try:
        if output.exists():
            raise ValueError(f"拒绝覆盖 {output}")
        fields = names(group)
        x, _, data, frames, meta = load(source, None, columns, fields, descriptor, cutoff, bins, structures)
        rows = table(metadata)[1] if metadata else data
        if rows is None or len(rows) != len(x):
            raise ValueError("需要与输入等长的分组 CSV，请检查 --metadata")
        groups = {}
        for i, row in enumerate(rows):
            groups.setdefault(label(row, fields), []).append(i)
        if allocation == "custom":
            counts = custom_quotas(quotas, fields, groups, number, min_per_group)
        else:
            if quotas:
                raise ValueError("--quotas 仅适用于 custom")
            counts = allocate([len(g) for g in groups.values()], number, allocation, min_per_group)
        selections, stats = [], []
        rng = np.random.default_rng(seed) if seed is not None else None
        with np.errstate(over="raise", invalid="raise"):
            matrix, _ = scale_features(x, None, scale)
            for (key, indices), count in zip(groups.items(), counts):
                group_id = json.dumps(key, ensure_ascii=False)
                radius = None
                for local, distance, radius in select(matrix[indices], int(count), rng):
                    selections.append((indices[local], distance, radius, group_id))
                stats.append((group_id, len(indices), int(count), radius))
        meta.update(source=str(source), scale=scale, seed=seed, group=fields, allocation=allocation,
                    min_per_group=min_per_group, metadata=str(metadata) if metadata else None,
                    quotas=str(quotas) if quotas else None)
        save(output, x, frames, selections, meta, stats)
    except ImportError as exc:
        typer.echo(f"结构请安装 tcct[structure]，SOAP 请安装 tcct[soap]: {exc}", err=True)
        raise typer.Exit(1)
    except Exception as exc:
        typer.echo(f"分层 FPS 失败: {exc}", err=True)
        raise typer.Exit(1)
