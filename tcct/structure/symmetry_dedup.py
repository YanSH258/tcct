"""Group site decorations under parent symmetries or match relaxed crystals."""
import csv
import json
from pathlib import Path
from typing import Optional

import numpy as np
import typer


def frames(source, pattern=None, parent=None):
    from ase.io import iread
    from tcct.structure.convert import read_single_cif

    if source.is_file():
        paths = [source]
    else:
        paths = sorted(p for p in source.glob(pattern or "**/*") if p.is_file()
                       and (parent is None or p.resolve() != parent.resolve())
                       and (pattern or p.suffix.lower() in {".cif", ".xyz", ".extxyz", ".vasp"}
                            or p.name in {"POSCAR", "CONTCAR"}))
    for path in paths:
        items = ([read_single_cif(path)[0]] if path.suffix.lower() == ".cif"
                 else iread(path, index=":"))
        for i, atoms in enumerate(items):
            if (not len(atoms) or not atoms.pbc.all() or not np.isfinite(atoms.positions).all()
                    or not np.isfinite(atoms.cell.array).all() or atoms.cell.rank != 3
                    or np.linalg.matrix_rank(atoms.cell.array) != 3 or not atoms.numbers.all()):
                raise ValueError(f"{path} frame {i}: 需要完整三维周期晶胞、有限坐标及明确元素")
            yield str(path), i, atoms


class Parent:
    def __init__(self, atoms, symprec):
        from scipy.spatial import cKDTree
        from pymatgen.io.ase import AseAtomsAdaptor
        from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

        self.cell = atoms.cell.array
        self.frac = atoms.get_scaled_positions() % 1
        self.tree = cKDTree(self.frac, boxsize=1)
        self.bound = np.linalg.norm(np.linalg.inv(self.cell), 2)
        analyzer = SpacegroupAnalyzer(AseAtomsAdaptor.get_structure(atoms), symprec=symprec,
                                      angle_tolerance=-1)
        self.symbol = analyzer.get_space_group_symbol()
        perms = set()
        for op in analyzer.get_symmetry_operations():
            perm = self.assign(op.operate_multi(self.frac), symprec)
            if not np.array_equal(atoms.numbers[perm], atoms.numbers):
                raise ValueError("母结构对称操作改变元素，请检查 symprec")
            perms.add(tuple(perm))
        self.ops = np.asarray(sorted(perms))
        self.symbols = atoms.get_chemical_symbols()

    def assign(self, frac, tol):
        # Fractional search radius bounds the Cartesian sphere even for skew cells.
        from ase.geometry import find_mic

        hits = self.tree.query_ball_point(frac % 1, self.bound * tol + 1e-12)
        rows = np.repeat(np.arange(len(frac)), [len(h) for h in hits])
        cols = np.asarray([j for h in hits for j in h], dtype=int)
        if not len(cols):
            raise ValueError("无匹配母位点，请检查原点、晶胞与容差")
        _, dist = find_mic((frac[rows] - self.frac[cols]) @ self.cell, self.cell)
        valid = dist <= tol + 1e-10
        if not np.all(np.bincount(rows[valid], minlength=len(frac)) == 1):
            raise ValueError("存在缺失或多义的母位点映射，请检查坐标与容差")
        sites = cols[valid]
        if len(set(sites)) != len(sites):
            raise ValueError("多个原子映射到同一母位点")
        return sites

    def key(self, atoms, tol, merge):
        # A CIF reader may express the same lattice in a rotated Cartesian frame.
        cell = atoms.cell.array
        if not np.allclose(cell @ cell.T, self.cell @ self.cell.T, atol=1e-5, rtol=1e-6):
            raise ValueError("占位模式要求母结构和候选使用相同晶胞")
        sites = self.assign(atoms.get_scaled_positions(), tol)
        labels = np.zeros(len(self.frac), dtype=int)  # 0 is a vacancy
        labels[sites] = [-1 if a.symbol in merge else a.number for a in atoms]
        orbit = {row.tobytes() for row in labels[self.ops]}
        return min(orbit), len(orbit)


def group(source, output, parent, mode, pattern, merge_species, symprec, site_tol, ltol, stol, angle_tol):
    from ase.data import atomic_numbers
    from ase.io import write

    if output.exists():
        raise ValueError(f"拒绝覆盖 {output}")
    if mode not in {"occupation", "geometry", "structure"}:
        raise ValueError("mode 应为 occupation、geometry 或 structure")
    if not all(np.isfinite(x) and x > 0 for x in (symprec, site_tol, ltol, stol, angle_tol)):
        raise ValueError("容差必须为有限正数")
    merge = {s.strip() for s in merge_species.split(",")} if merge_species else set()
    if mode == "geometry":
        if len(merge) < 2 or not merge <= (set(atomic_numbers) - {"X"}):
            raise ValueError("geometry 需要 --merge-species 指定至少两种合法元素")
    elif merge:
        raise ValueError("--merge-species 仅适用于 geometry")
    model = None
    if mode == "structure":
        from pymatgen.analysis.structure_matcher import StructureMatcher
        from pymatgen.io.ase import AseAtomsAdaptor
        if parent:
            raise ValueError("structure 模式无需 --parent")
        matcher = StructureMatcher(ltol=ltol, stol=stol, angle_tol=angle_tol,
                                   primitive_cell=False, scale=False)
    else:
        if parent is None or not parent.is_file():
            raise ValueError("占位识别需要单帧 --parent 文件")
        items = list(frames(parent))
        if len(items) != 1:
            raise ValueError("母结构须为单帧")
        model = Parent(items[0][2], symprec)
    keys, representatives, crystals, rows, counts = {}, [], [], [], []
    for path, i, atoms in frames(source, pattern, parent):
        if model:
            try:
                key, size = model.key(atoms, site_tol, merge)
            except ValueError as exc:
                raise ValueError(f"{path} frame {i}: {exc}") from exc
            gid = keys.setdefault(key, len(keys))
        else:
            crystal = AseAtomsAdaptor.get_structure(atoms)
            gid = next((j for j, ref in enumerate(crystals) if matcher.fit(ref, crystal)), len(crystals))
            size = ""
            if gid == len(crystals):
                crystals.append(crystal)
        if gid == len(representatives):
            representatives.append(atoms)
            counts.append(0)
        rows.append([path, i, gid, counts[gid] == 0, size])
        counts[gid] += 1
    if not rows:
        raise ValueError("未找到候选结构")
    output.mkdir(parents=True)
    write(output / "unique.extxyz", representatives, format="extxyz")
    with (output / "mapping.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "frame", "group", "representative", "orbit_size", "input_count"])
        for row in rows:
            writer.writerow(row + [counts[row[2]]])
    if model:
        with (output / "site_orbits.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["site", "element", "representative"])
            writer.writerows((i, el, int(model.ops[:, i].min())) for i, el in enumerate(model.symbols))
    info = dict(mode=mode, frames=len(rows), unique=len(counts), parent=str(parent) if parent else None,
                space_group=model.symbol if model else None, merge_species=sorted(merge),
                symprec=symprec, site_tol=site_tol, ltol=ltol, stol=stol, angle_tol=angle_tol)
    (output / "summary.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    typer.echo(f"{len(rows)} frames -> {len(counts)} groups: {output}")


def symmetry_dedup(
    source: Path = typer.Argument(Path("."), help="结构文件、多帧 extxyz 或目录"),
    parent: Optional[Path] = typer.Option(None, help="完整占位的母晶胞"),
    mode: str = typer.Option("occupation", help="occupation / geometry / structure"),
    merge_species: str = typer.Option("", help="geometry 合并元素，如 Mg,Zn"),
    pattern: Optional[str] = typer.Option(None, help="目录 glob"),
    symprec: float = typer.Option(0.001, help="母结构空间群容差 Å"),
    site_tol: float = typer.Option(0.1, help="母位点匹配容差 Å"),
    ltol: float = typer.Option(0.2, help="相对晶格长度容差"),
    stol: float = typer.Option(0.3, help="归一化位点容差"),
    angle_tol: float = typer.Option(5.0, help="晶格角容差 °"),
    output: Path = typer.Option(Path("symmetry_results"), "--output", "-o"),
):
    """按母结构占位或晶体匹配分组，输出 unique.extxyz 和 mapping.csv。

    示例：tcct structure symmetry-dedup pool.xyz --parent parent.cif
    """
    try:
        group(source, output, parent, mode, pattern, merge_species, symprec, site_tol, ltol, stol, angle_tol)
    except ImportError as exc:
        typer.echo(f"请安装 tcct[structure]: {exc}", err=True)
        raise typer.Exit(1)
    except Exception as exc:
        typer.echo(f"对称性识别失败: {exc}", err=True)
        raise typer.Exit(1)
