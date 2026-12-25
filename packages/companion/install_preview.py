"""Offline per-user installer for a separately reviewed Companion wheel.

Requires Python with venv/ensurepip. Does not install Java, Docker or Tk,
run the GUI, request elevation, modify PATH or download dependencies.
"""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import venv


def install(wheel, expected, target):
    wheel, target = Path(wheel).resolve(), Path(target).expanduser().absolute()
    if not re.fullmatch(r"[a-f0-9]{64}",expected) or not re.fullmatch(
            r"twoweeksphase_companion_preview-[A-Za-z0-9._]+-py3-none-any\.whl",wheel.name):
        raise ValueError("Expected reviewed Companion wheel and SHA-256.")
    if not wheel.is_file() or wheel.stat().st_size>32*1024*1024:
        raise ValueError("Wheel missing or too large.")
    if hashlib.sha256(wheel.read_bytes()).hexdigest()!=expected:
        raise ValueError("Wheel digest mismatch.")
    if target.exists() or target.is_symlink():
        raise ValueError("Choose a new installation directory.")
    target.mkdir(mode=0o700,parents=False)
    marker=target/".incomplete"
    marker.write_text("Installation incomplete. Do not launch.\n",encoding="utf-8")
    venv.EnvBuilder(with_pip=True).create(target/"venv")
    scripts=target/"venv"/("Scripts" if sys.platform=="win32" else "bin")
    python=scripts/("python.exe" if sys.platform=="win32" else "python")
    subprocess.run([str(python),"-I","-m","pip","--isolated","--disable-pip-version-check",
                    "install","--no-index","--no-deps",str(wheel)],check=True)
    subprocess.run([str(python),"-I","-m","twp_companion","--help"],check=True)
    marker.unlink()
    return scripts/("twp-desktop.exe" if sys.platform=="win32" else "twp-desktop")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel",required=True)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--target",required=True)
    args=parser.parse_args()
    try:
        launcher=install(args.wheel,args.sha256,args.target)
    except (ValueError,OSError,subprocess.CalledProcessError):
        print("Installation failed or incomplete. No automatic cleanup or launch.",file=sys.stderr)
        return 2
    print("Installed local preview. Desktop launcher:",launcher)
    return 0


if __name__=="__main__":
    sys.exit(main())
