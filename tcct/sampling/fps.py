"""Greedy maximin selection without a quadratic distance matrix."""
import csv
import json
from pathlib import Path
from typing import Optional

import numpy as np
import typer

from .features import load


def scale_features(x, ref, scale):
    if scale == "none":
        return x, ref
    if scale != "standard":
        raise ValueError("scale 应为 none 或 standard")
    mean, std = x.mean(axis=0), x.std(axis=0)
    std[std == 0] = 1
    return (x - mean) / std, None if ref is None else (ref - mean) / std


def select(x, count, rng=None, reference=None):
    """Yield local index, pre-selection distance and remaining covering radius."""
    if not 0 <= count <= len(x):
        raise ValueError("采样数超过候选数")
    nearest = np.full(len(x), np.inf)

    def update(anchor):
        # Bound temporary arrays even for wide SOAP vectors.
        step = max(1, 1000000 // x.shape[1])
        for start in range(0, len(x), step):
            sl = slice(start, start + step)
            delta = x[sl] - anchor
            squared = np.einsum("ij,ij->i", delta, delta)
            if not np.isfinite(squared).all():
                raise ValueError("距离溢出，请缩放特征")
            np.minimum(nearest[sl], squared, out=nearest[sl])

    if reference is not None:
        for row in reference:
            update(row)
    for rank in range(count):
        if rank == 0 and reference is None:
            if rng is None:
                update(x.mean(axis=0))
                pick = int(nearest.argmax())
                nearest.fill(np.inf)
            else:
                pick = int(rng.integers(len(x)))
            distance = None
        else:
            pick = int(nearest.argmax())
            distance = float(np.sqrt(nearest[pick]))
        update(x[pick])
        nearest[pick] = -np.inf
        yield pick, distance, float(np.sqrt(max(0, nearest.max())))


def save(output, x, frames, selections, meta, stats=None):
    output.mkdir(parents=True)
    indices = [item[0] for item in selections]
    np.savetxt(output / "selected_indices.txt", indices, fmt="%d")
    np.save(output / "selected.npy", x[indices])
    if frames is not None:
        from ase.io import write
        write(output / "selected.extxyz", [frames[i] for i in indices], format="extxyz")
    with (output / "selection_order.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["index", "distance_before", "radius_after", "group"])
        writer.writerows(selections)
    if stats is not None:
        with (output / "group_statistics.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["group", "available", "selected", "radius"])
            writer.writerows(stats)
    meta.update(candidates=len(x), dimensions=x.shape[1], selected=len(indices), index_base=0)
    (output / "summary.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    typer.echo(f"{len(x)} -> {len(indices)}: {output}")


def fps(
    source: Path = typer.Argument(Path("features.csv"), help="CSV、NPY 或 ASE 轨迹"),
    number: int = typer.Option(..., "--number", "-n", min=1, help="总采样数"),
    columns: str = typer.Option("", help="CSV 特征列，逗号分隔"),
    structures: Optional[Path] = typer.Option(None, help="按矩阵行对齐的轨迹"),
    descriptor: str = typer.Option("auto", help="auto / pairs / soap"),
    cutoff: float = typer.Option(5.0, help="结构描述符截断半径 Å"),
    bins: int = typer.Option(50, help="pairs 每种原子对的分箱数"),
    scale: str = typer.Option("none", help="none 或 standard"),
    seed: Optional[int] = typer.Option(None, min=0, help="随机首点种子，默认选离质心最远点"),
    reference: Optional[Path] = typer.Option(None, help="已有特征或轨迹，作为初始覆盖集"),
    output: Path = typer.Option(Path("sampling_results"), "--output", "-o"),
):
    """从特征或轨迹选最远点，输出原始索引、特征、距离记录及可用的结构帧。

    示例：tcct sampling fps features.npy -n 50 --reference train.npy
    """
    try:
        if output.exists():
            raise ValueError(f"拒绝覆盖 {output}")
        if seed is not None and reference:
            raise ValueError("已有参考集时不使用随机首点")
        x, ref, _, frames, meta = load(source, reference, columns, (), descriptor, cutoff, bins, structures)
        rng = np.random.default_rng(seed) if seed is not None else None
        with np.errstate(over="raise", invalid="raise"):
            matrix, anchors = scale_features(x, ref, scale)
            selections = [(*item, "") for item in select(matrix, number, rng, anchors)]
        meta.update(source=str(source), scale=scale, seed=seed, reference=str(reference) if reference else None,
                    radius=selections[-1][2])
        save(output, x, frames, selections, meta)
    except ImportError as exc:
        typer.echo(f"结构请安装 tcct[structure]，SOAP 请安装 tcct[soap]: {exc}", err=True)
        raise typer.Exit(1)
    except Exception as exc:
        typer.echo(f"FPS 失败: {exc}", err=True)
        raise typer.Exit(1)
