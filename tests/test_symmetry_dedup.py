import csv
import json

import pytest
from ase import Atoms
from ase.build import bulk
from ase.io import read, write
from typer.testing import CliRunner

from tcct.cli import app


def run(tmp_path, *args):
    return CliRunner().invoke(app, ["structure", "symmetry-dedup", str(tmp_path / "pool.xyz"),
                                    "-o", str(tmp_path / "out"), *map(str, args)])


def test_vacancy_and_species(tmp_path):
    base = bulk("NaCl", "rocksalt", a=5.64, cubic=True)
    parent = tmp_path / "parent.cif"
    write(parent, base)
    pool = []
    for i in [0, 2, 1]:
        a = base.copy()
        del a[i]
        pool.append(a[::-1])
    write(tmp_path / "pool.xyz", pool)
    result = run(tmp_path, "--parent", parent)
    assert result.exit_code == 0, result.output
    with (tmp_path / "out/mapping.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [r["group"] for r in rows] == ["0", "0", "1"]
    assert rows[0]["orbit_size"] == "4" and rows[0]["input_count"] == "2"
    assert len(read(tmp_path / "out/unique.extxyz", ":")) == 2
    assert run(tmp_path, "--parent", parent).exit_code != 0


@pytest.mark.parametrize("mode,expected", [("occupation", 2), ("geometry", 1)])
def test_skew_alloy(tmp_path, mode, expected):
    base = bulk("Cu") * (2, 1, 1)
    write(tmp_path / "parent.xyz", base)
    frames = []
    for i, el in [(0, "Al"), (1, "Al"), (0, "Ni")]:
        a = base.copy()
        a[i].symbol = el
        a.positions[i] += base.cell[1]
        frames.append(a)
    write(tmp_path / "pool.xyz", frames)
    extra = ["--merge-species", "Al,Ni"] if mode == "geometry" else []
    r = run(tmp_path, "--parent", tmp_path / "parent.xyz", "--mode", mode, *extra)
    assert r.exit_code == 0, r.output
    assert json.loads((tmp_path / "out/summary.json").read_text())["unique"] == expected


def test_relaxed(tmp_path):
    a = bulk("Si")
    b = a[::-1]
    b.translate([1, 2, 3])
    b.set_cell(b.cell * 1.002, scale_atoms=True)
    write(tmp_path / "pool.xyz", [a, b, bulk("Ge")])
    result = run(tmp_path, "--mode", "structure")
    assert result.exit_code == 0, result.output
    assert len(read(tmp_path / "out/unique.extxyz", ":")) == 2


@pytest.mark.parametrize("position", [0, 1, 0.55])
def test_collision_missing_ambiguous(tmp_path, position):
    base = Atoms("Li2", positions=[[0, 0, 0], [2, 0, 0]], cell=[4, 5, 6], pbc=True)
    write(tmp_path / "parent.xyz", base)
    base.positions[1, 0] = position
    write(tmp_path / "pool.xyz", base)
    r = run(tmp_path, "--parent", tmp_path / "parent.xyz", "--site-tol", 1.1 if position == 1 else 0.1)
    assert r.exit_code == 1 and "位点" in r.output
    assert not (tmp_path / "out").exists()
