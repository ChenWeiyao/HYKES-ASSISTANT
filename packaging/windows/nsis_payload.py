"""Build a fixed install and uninstall list from the PyInstaller distribution."""
from pathlib import Path
import sys


def payload(source: Path, output: Path) -> None:
    executable = "HaidoOpen.exe"
    exe = source / executable
    runtime = source / "_internal"
    if not exe.is_file() or not runtime.is_dir() or set(source.iterdir()) != {exe, runtime}:
        raise SystemExit(f"Expected only {executable} and _internal in the distribution folder")
    if source.is_symlink() or source.is_junction():
        raise SystemExit("Expected a local distribution folder")

    files = [exe]
    dirs = [runtime]
    for directory in dirs:
        if directory.is_symlink() or directory.is_junction():
            raise SystemExit(f"Unsupported linked folder: {directory}")
        for entry in sorted(directory.iterdir()):
            if entry.is_dir():
                dirs.append(entry)
            elif entry.is_file() and not entry.is_symlink():
                files.append(entry)
            else:
                raise SystemExit(f"Unsupported runtime entry: {entry}")
    if len(files) < 2 or exe.is_symlink():
        raise SystemExit("Empty runtime or invalid executable")

    def checked(path: Path) -> str:
        text = str(path)
        if any(c in text for c in ('$', '"', '\n', '\r')):
            raise SystemExit(f"Unsupported NSIS path: {text!r}")
        return text

    def target(path: Path) -> str:
        return "$INSTDIR" if path == source else "$INSTDIR\\" + checked(path.relative_to(source))

    lines = [f"!define PAYLOAD_KB {(sum(f.stat().st_size for f in files) + 1023) // 1024}",
             "!macro InstallPayload"]
    previous = None
    for entry in files:
        if entry.parent != previous:
            lines.append(f'SetOutPath "{target(entry.parent)}"')
            previous = entry.parent
        lines.append(f'File "{checked(entry)}"')
    lines.extend(["!macroend", "!macro RemoveRuntime"])
    lines.extend(f'Delete "{target(f)}"' for f in files[1:])
    lines.extend(f'RMDir "{target(d)}"' for d in reversed(dirs))
    lines.append("!macroend")
    output.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: nsis_payload.py SOURCE OUTPUT")
    payload(Path(sys.argv[1]), Path(sys.argv[2]))
