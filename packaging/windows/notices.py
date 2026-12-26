"""Collect license texts from the same environment that built HaidoOpen."""
from importlib import metadata
from pathlib import Path
import shutil
import sys


ROOT = Path(__file__).resolve().parents[2]
PACKAGES = (
    "PyQt5", "PyQt5-Qt5", "PyQt5-sip", "requests", "urllib3", "certifi", "idna",
    "charset-normalizer", "psutil", "beautifulsoup4", "soupsieve", "lxml", "Pillow",
    "PyInstaller",
)


def collect(runtime: Path, makensis: str = "makensis.exe") -> None:
    if not runtime.is_dir() or runtime.name != "_internal":
        raise SystemExit("Expected the PyInstaller _internal directory")
    output = runtime / "licenses"
    output.mkdir(exist_ok=True)
    for name in ("LICENSE", "THIRD_PARTY.md"):
        shutil.copyfile(ROOT / name, output / name)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", output / "Python.txt")
    versions = [f"Python {sys.version.split()[0]}"]

    # PyInstaller hooks may pull additional packages into the frozen application.
    packages = list(PACKAGES)
    for package in ("typing_extensions", "packaging", "setuptools"):
        try:
            metadata.version(package)
        except metadata.PackageNotFoundError:
            continue
        packages.append(package)
    if (runtime / "cryptography").is_dir():
        packages.extend(("cryptography", "cffi", "pycparser"))

    for package in packages:
        dist = metadata.distribution(package)
        versions.append(f"{package} {dist.version}")
        dest = output / package
        dest.mkdir(exist_ok=True)
        # The PyQt5 wheel declares GPLv3 in its metadata but omits the text.
        if package == "PyQt5":
            shutil.copyfile(ROOT / "LICENSE", dest / "LICENSE")
            continue
        found = False
        for entry in dist.files or ():
            if not entry.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "COPYRIGHT")):
                continue
            if not any(part.endswith(".dist-info") for part in entry.parts) or ".." in entry.parts:
                continue
            # Keep the bundled subpackages of setuptools separate.
            target = dest / entry if "_vendor" in entry.parts else dest / entry.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist.locate_file(entry), target)
            found = True
        if not found:
            raise SystemExit(f"No license file found for {package} {dist.version}")

    compiler = shutil.which(makensis)
    if compiler:
        folder = Path(compiler).resolve().parent
        if folder.name.lower() == "bin":
            folder = folder.parent
        if (folder / "COPYING").is_file():
            shutil.copyfile(folder / "COPYING", output / "NSIS.txt")
    (output / "versions.txt").write_text("\n".join(versions) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit("Usage: notices.py DIST/_internal [makensis.exe]")
    collect(Path(sys.argv[1]), *sys.argv[2:])
