import csv

import numpy as np
import pytest
from ase.build import bulk
from ase.io import read, write
from typer.testing import CliRunner

from tcct.cli import app
from tcct.sampling.stratified_fps import allocate


def test_targets():
    assert list(allocate([1, 4, 9], 6, "sqrt", 0)) == [1, 2, 3]
    assert list(allocate([1, 4, 9], 9, "equal", 1)) == [1, 4, 4]
    assert list(allocate([2, 4, 6], 6, "proportional", 0)) == [1, 2, 3]
    assert list(allocate([1, 2, 2], 2, "equal", 0)) == [1, 1, 0]
    with pytest.raises(ValueError):
        allocate([2, 2], 1, "sqrt", 1)


@pytest.mark.parametrize("method", ["sqrt", "equal", "proportional"])
def test_capacity(method):
    rng = np.random.default_rng(2)
    for _ in range(200):
        sizes = rng.integers(1, 80, size=20)
        minimum = rng.integers(0, 8)
        lower = np.minimum(sizes, minimum)
        n = rng.integers(lower.sum(), sizes.sum() + 1)
        result = allocate(sizes, n, method, minimum)
        assert result.sum() == n
        assert (lower <= result).all() and (result <= sizes).all()


def run(tmp_path, source, *args):
    return CliRunner().invoke(app, ["sampling", "stratified-fps", str(tmp_path / source),
                                    "-o", str(tmp_path / "out"), *map(str, args)])


def test_multigroup(tmp_path):
    (tmp_path / "x.csv").write_text("p,t,x\na,2,0\nb,2,1\na,3,2\na,2,3\na,2,6\n")
    r = run(tmp_path, "x.csv", "--group", "p,t", "-n", 4)
    assert r.exit_code == 0, r.output
    assert np.load(tmp_path / "out/selected.npy").tolist() == [[0], [6], [1], [2]]


def test_quota_trajectory(tmp_path):
    write(tmp_path / "x.xyz", [bulk(s) for s in ["Cu", "Ni", "Al", "Fe"]])
    meta, quotas = tmp_path / "meta.csv", tmp_path / "quota.csv"
    meta.write_text("p\na\nb\na\na\n")
    quotas.write_text("p,quota\nb,1\na,2\n")
    r = run(tmp_path, "x.xyz", "--group", "p", "-n", 3, "--metadata", meta,
            "--allocation", "custom", "--quotas", quotas)
    assert r.exit_code == 0, r.output
    with (tmp_path / "out/group_statistics.csv").open() as f:
        assert [r["selected"] for r in csv.DictReader(f)] == ["2", "1"]
    frames = read(tmp_path / "out/selected.extxyz", ":")
    assert len(frames) == 3 and frames[-1][0].symbol == "Ni"


@pytest.mark.parametrize("rows", ["a,1", "a,1\na,1", "a,0\nb,2", "a,2\nb,1"])
def test_invalid_quotas(tmp_path, rows):
    (tmp_path / "x.csv").write_text("p,x\na,0\nb,2\n")
    quotas = tmp_path / "quota.csv"
    quotas.write_text("p,quota\n" + rows)
    r = run(tmp_path, "x.csv", "--group", "p", "-n", 2, "--allocation", "custom", "--quotas", quotas)
    assert r.exit_code == 1 and not (tmp_path / "out").exists()
