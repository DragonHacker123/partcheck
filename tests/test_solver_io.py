"""Finding the solvers, reading their output, and refusing output that is bad."""

import os
import sys

import numpy as np
import pytest

from partcheck import SolverError, ToolNotFoundError
from partcheck import tools as tools_module
from partcheck.ccx import _run_ccx, read_frd_block, read_frequencies, read_total_force, von_mises
from partcheck.tools import Tool, _environment, find_ccx, find_gmsh

# Copied from CalculiX 2.21 output. Values are not always separated by spaces.
FRD = """\
 -4  DISP        4    1
 -5  D1          1    2    1    0
 -1         1 0.00000E+00 0.00000E+00 0.00000E+00
 -1         2 1.00000E-03-2.00000E-03 3.00000E+00
 -3
 -4  STRESS      6    1
 -5  SXX         1    4    1    1
 -1         1-4.96114E+01-1.60011E+01-1.32423E+01-6.23062E+00-2.40089E+00 1.95204E+00
 -1         2 4.94747E+01 1.57719E+01 1.32082E+01 6.23159E+00-2.36853E+00 2.03961E+00
 -3
"""
DAT_STATIC = """
 total force (fx,fy,fz) for set FIXED and time  0.1000000E+01

       -1.189910E-10 -1.769584E-10  2.000000E+01
"""
DAT_MODAL = """
     E I G E N V A L U E   O U T P U T

 MODE NO    EIGENVALUE                       FREQUENCY
                                     REAL PART            IMAGINARY PART
                           (RAD/TIME)      (CYCLES/TIME     (RAD/TIME)

      1   0.6974923E+07   0.2641008E+04   0.4203295E+03   0.0000000E+00
      2   0.2744462E+08   0.5238762E+04   0.8337748E+03   0.0000000E+00

     P A R T I C I P A T I O N   F A C T O R S

MODE NO.   X-COMPONENT     Y-COMPONENT     Z-COMPONENT     X-ROTATION      Y-ROTATION      Z-ROTATION

      1  -0.2031540E-07   0.1477499E-06  -0.4896571E-02  -0.1110222E-05   0.3563352E+00   0.1045780E-04
"""


def test_read_frd_block():
    assert read_frd_block(FRD, "DISP", 3, 2)[1].tolist() == [0.001, -0.002, 3.0]
    assert read_frd_block(FRD, "STRESS", 6, 2)[0].tolist() == [
        -49.6114, -16.0011, -13.2423, -6.23062, -2.40089, 1.95204,
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no DISP"),
        (FRD.replace(" 3.00000E+00", "         NaN"), "cannot read"),
        (FRD.replace(" -1         2 1.0", " -9         2 1.0"), "missing"),
        (FRD.split(" -3")[0], "cut short"),
        (FRD + FRD, "more than one"),
    ],
)
def test_damaged_results_are_errors(text, message):
    with pytest.raises(SolverError, match=message):
        read_frd_block(text, "DISP", 3, 2)


def test_read_dat():
    assert read_total_force(DAT_STATIC)[2] == 20.0
    assert read_frequencies(DAT_MODAL) == [420.3295, 833.7748]
    for reader in (read_total_force, read_frequencies):
        with pytest.raises(SolverError):
            reader("nothing here")
    with pytest.raises(SolverError, match="not positive"):
        read_frequencies(DAT_MODAL.replace("  0.6974923E+07", " -0.6974923E+07"))


def test_von_mises():
    uniaxial, shear, hydrostatic = [100, 0, 0, 0, 0, 0], [0, 0, 0, 0, 50, 0], [70, 70, 70, 0, 0, 0]
    expected = [100, 50 * np.sqrt(3), 0]
    assert von_mises(np.array([uniaxial, shear, hydrostatic], dtype=float)) == pytest.approx(expected)


@pytest.fixture
def program(tmp_path):
    """An empty file that counts as an executable on this system."""

    def make(folder: str, name: str):
        path = tmp_path / folder / (name + (".exe" if os.name == "nt" else ""))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        path.chmod(0o755)
        return path

    return make


@pytest.mark.parametrize(
    ("find", "name", "variable"), [(find_ccx, "ccx", "PARTCHECK_CCX"), (find_gmsh, "gmsh", "PARTCHECK_GMSH")]
)
def test_tools_come_from_the_variable_then_path(find, name, variable, program, tmp_path, monkeypatch):
    on_path, from_variable = program("path", name), program("elsewhere", "custom")
    monkeypatch.setattr(tools_module.sysconfig, "get_path", lambda _: str(tmp_path / "no-scripts"))
    monkeypatch.setenv("PATH", str(on_path.parent))
    monkeypatch.delenv(variable, raising=False)
    assert os.path.samefile(find().command[0], on_path)

    monkeypatch.setenv(variable, str(from_variable))
    assert os.path.samefile(find().command[0], from_variable)

    # A wrong value must not fall back to the copy on PATH.
    monkeypatch.setenv(variable, str(tmp_path / "missing"))
    with pytest.raises(ToolNotFoundError, match=variable):
        find()

    monkeypatch.delenv(variable)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(ToolNotFoundError, match="README"):
        find()


def test_gmsh_from_pip_is_found_in_an_environment_that_is_not_activated(tmp_path, monkeypatch):
    (tmp_path / "gmsh").write_text("#!/usr/bin/env python\n")
    monkeypatch.setattr(tools_module.sysconfig, "get_path", lambda _: str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("PARTCHECK_GMSH", raising=False)
    assert find_gmsh().command == (sys.executable, str(tmp_path / "gmsh"))


def test_conda_dlls_are_found_without_activating_the_environment(program, tmp_path):
    ccx = program("Library/bin", "ccx")
    assert _environment(ccx) == dict(os.environ)
    dlls = tmp_path / "Library" / "mingw-w64" / "bin"
    dlls.mkdir(parents=True)
    assert _environment(ccx)["PATH"].split(os.pathsep)[0] == str(dlls)


WRITE = "open('job.frd', 'w').close()"


@pytest.mark.parametrize(
    ("script", "message"),
    [
        (
            f"{WRITE}; print('*ERROR in e_c3d: nonpositive jacobian'); print('Job finished')",
            "did not finish the job analysis:\n.*nonpositive jacobian",
        ),
        (f"{WRITE}; print('stopped early')", "did not finish the job"),
        ("import sys; print('*ERROR reading input'); sys.exit(201)", "exited with code 201"),
        ("import time; time.sleep(60)", "did not finish within"),
        ("print('Job finished')", "did not write job.frd"),  # though an old one is there
    ],
)
def test_solver_failures_are_errors(tmp_path, script, message):
    (tmp_path / "fake.py").write_text(script)
    (tmp_path / "job.frd").write_text("results of an earlier run")
    fake = Tool("ccx", (sys.executable, str(tmp_path / "fake.py")))
    with pytest.raises(SolverError, match=message):
        _run_ccx(fake, "job", tmp_path, timeout_s=2 if "sleep" in script else 60, writes=["job.frd"])
