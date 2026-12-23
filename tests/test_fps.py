import json

import numpy as np
import pytest
from ase.build import molecule
from ase.io import read, write
from typer.testing import CliRunner

from tcct.cli import app
from tcct.sampling.fps import select


def invoke(tmp_path, source, *args):
    return CliRunner().invoke(app, ["sampling", "fps", str(tmp_path / source),
                                    "-o", str(tmp_path / "out"), *map(str, args)])


@pytest.mark.parametrize("reference", [True, False])
def test_brute_force(reference):
    rng = np.random.default_rng(33)
    x = rng.normal(size=(35, 7))
    anchors = rng.normal(size=(5, 7)) if reference else None
    if reference:
        distances = np.linalg.norm(x[:, None] - anchors[None, :], axis=-1).min(axis=1)
    seen = []
    for index, d, radius in select(x, 17, reference=anchors):
        if anchors is None:
            assert d is None
            assert index == np.argmax(np.linalg.norm(x - x.mean(axis=0), axis=1))
            anchors = x[[index]]
        else:
            assert index == np.argmax(distances)
            assert np.isclose(d, distances.max())
            anchors = np.vstack([anchors, x[index]])
        seen.append(index)
        distances = np.linalg.norm(x[:, None] - anchors[None, :], axis=-1).min(axis=1)
        assert np.isclose(radius, distances.max())
    assert len(set(seen)) == 17


def test_constant_seed():
    def sample():
        return list(select(np.zeros((10, 1)), 10, np.random.default_rng(7)))
    assert sample() == sample()
    assert len(set(i for i, _, _ in sample())) == 10


def test_reference_columns(tmp_path):
    (tmp_path / "x.csv").write_text("a,id,b\n0,A,1\n1,B,1\n4,C,1\n")
    (tmp_path / "ref.csv").write_text("b,a\n1,0\n")
    args = ["--columns", "a,b", "--scale", "standard", "--reference", tmp_path / "ref.csv", "-n", 2]
    r = invoke(tmp_path, "x.csv", *args)
    assert r.exit_code == 0, r.output
    assert np.load(tmp_path / "out/selected.npy").tolist() == [[4, 1], [1, 1]]
    assert invoke(tmp_path, "x.csv", *args).exit_code == 1


@pytest.mark.parametrize("data", [[], [[np.inf]], [[np.nan]], [[1]], [1, 2], [[1j], [2j]]])
def test_invalid(tmp_path, data):
    np.save(tmp_path / "x.npy", data)
    assert invoke(tmp_path, "x.npy", "-n", 2).exit_code == 1
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("kind", ["pairs", "soap"])
def test_molecules(tmp_path, kind):
    if kind == "soap":
        pytest.importorskip("dscribe")
    write(tmp_path / "pool.xyz", [molecule("H2O"), molecule("CO2"), molecule("H2O")])
    r = invoke(tmp_path, "pool.xyz", "--descriptor", kind, "-n", 2)
    assert r.exit_code == 0, r.output
    assert {a.get_chemical_formula() for a in read(tmp_path / "out/selected.extxyz", ":")} == {"H2O", "CO2"}
    assert json.loads((tmp_path / "out/summary.json").read_text())["radius"] == pytest.approx(0)
