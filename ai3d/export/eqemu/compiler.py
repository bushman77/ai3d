"""Run an installed EQGZI through Wine in a private scratch directory."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .archive import inspect_archive
from .generate import zone_name


def compile_zone(source, target, zone, compiler, wine="wine", *, required_textures=("terrain.png",),
                 expected_triangles=None, expected_materials=None, white_lighting=False, timeout=180):
    if type(timeout) is not int or not 1 <= timeout <= 86400:
        raise ValueError("Compiler timeout must be an integer from 1 to 86400 seconds")
    zone_name(zone)
    source, target = Path(source).resolve(), Path(target).resolve()
    compiler = Path(compiler).expanduser().resolve()
    if compiler.is_file():
        compiler = compiler.parent
    if not (compiler / "eqgzi.exe").is_file() or not (compiler / "gui").is_dir():
        raise ValueError("Compiler must point to an extracted EQGZI directory containing eqgzi.exe and gui/")
    if target.exists():
        raise ValueError("Output archive already exists: " + str(target))
    with tempfile.TemporaryDirectory(prefix="ai3d-eqgzi-") as temp:
        work = Path(temp) / "compiler"
        def ignore_root(directory, names):
            return {"cache", "out"} & set(names) if Path(directory) == compiler else set()
        shutil.copytree(compiler, work, ignore=ignore_root)
        shutil.copytree(source, work / "cache")
        (work / "out").mkdir()
        (work / "data").mkdir(exist_ok=True)
        print(f"EQGZI: compiling {zone} (timeout {timeout} seconds)", flush=True)
        try:
            result = subprocess.run([wine, "./eqgzi.exe", "import", zone], cwd=work,
                                    env={**os.environ, "WINEDEBUG": "-all"},
                                    capture_output=True, text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            def decode(value):
                return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else (value or "")
            log = decode(exc.stdout) + "\n" + decode(exc.stderr)
            raise RuntimeError(f"EQGZI exceeded {timeout} seconds. Last compiler output:\n{log[-6000:]}") from exc
        log = result.stdout + "\n" + result.stderr
        (target.parent / "compiler.log").write_text(log, encoding="utf-8")
        if result.returncode or "Saved successfully" not in log or "load_img " in log and " failed:" in log:
            raise RuntimeError("EQGZI failed:\n" + log[-6000:])
        compiled = work / "out" / f"{zone}.eqg"
        if not compiled.is_file():
            raise RuntimeError("EQGZI did not produce the expected archive")
        info = inspect_archive(compiled, zone, required_textures)
        for key, expected in (("triangles", expected_triangles), ("materials", expected_materials)):
            if expected is not None and info["terrain"][key] != expected:
                raise ValueError(f"Compiled {key} count {info['terrain'][key]} != {expected}")
        if white_lighting:
            from .lighting import white_light_archive
            return white_light_archive(compiled, target, zone, required_textures)
        shutil.copyfile(compiled, target)
    return inspect_archive(target, zone, required_textures)
