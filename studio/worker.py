"""Trusted entry point of the local macOS CAD process. Only execute after applying the profile."""

import ctypes
import resource
import sys
from pathlib import Path

# The interpreter runs with -I. Only add our installation, never the working directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


resource.setrlimit(resource.RLIMIT_CPU, (580, 600))
resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024**2,) * 2)


def main():
    # Import trusted modules before isolation. A review dependency cannot block
    # a design worker or an imported STEP from opening.
    if Path("../inspect.json").is_file():
        import casadi  # noqa: F401
        import coal  # noqa: F401
        import exudyn  # noqa: F401
        import exudyn.utilities  # noqa: F401

        import studio.assembly.connectors  # noqa: F401
        import studio.assembly.contact_graph  # noqa: F401
        import studio.assembly.disassembly  # noqa: F401
        import studio.assembly.dynamics  # noqa: F401
        import studio.assembly.solver  # noqa: F401
        import studio.checks.swept_dmu  # noqa: F401
        import studio.checks.swept_dmu_coupled  # noqa: F401
        import studio.dmu.engine  # noqa: F401
        import studio.dmu.envelope  # noqa: F401
        import studio.dmu.reachability  # noqa: F401
        import studio.dmu.recognition  # noqa: F401
        from studio.checks.interference import run_inspection as run
    else:
        import studio.assembly.connectors  # noqa: F401
        from studio.geometry.build import build

        if any(Path(name).is_file() for name in ("../design.json", "../view.step", "../snapshot.step")):
            run = build
        else:
            from functools import partial

            from studio.checks.interference import inspect_pair

            run = partial(build, inspect_pair)

    lib = ctypes.CDLL("/usr/lib/libsandbox.dylib")
    error = ctypes.c_char_p()
    if lib.sandbox_init(sys.argv[1].encode(), 0, ctypes.byref(error)) != 0:
        raise RuntimeError(error.value)
    # Allow standard Python `import` of user modules inside the isolated task folder (never overriding studio.*)
    task_root = str(Path("..").resolve())
    if task_root not in sys.path:
        sys.path.append(task_root)
    sys.argv = ["model.py"]
    run()


if __name__ == "__main__":
    main()
