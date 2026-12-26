"""发布者工具。只在本机解密签名密钥，安装包只携带公钥。"""
import argparse
import base64
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import update_manifest as manifest


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def dpapi(data, *, encrypt):
    crypt = ct.WinDLL("crypt32", use_last_error=True)
    call = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    buffer = ct.create_string_buffer(data)
    src = Blob(len(data), ct.cast(buffer, ct.c_void_p))
    dest = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN。保持当前用户范围，不启用本机所有账户共享。
    if not call(ct.byref(src), None, None, None, None, 1, ct.byref(dest)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(dest.data, dest.size)
    finally:
        ct.memset(dest.data, 0, dest.size)
        ct.windll.kernel32.LocalFree(ct.c_void_p(dest.data))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true", help="仅首次创建发布者密钥，绝不覆盖")
    args = parser.parse_args()
    path = Path(os.environ["LOCALAPPDATA"]) / "HaidoRelease" / "stable-ed25519.dpapi"
    if args.init:
        path.parent.mkdir(parents=True, exist_ok=True)
        key = Ed25519PrivateKey.generate()
        blob = dpapi(key.private_bytes_raw(), encrypt=True)
        with path.open("xb") as f:
            f.write(blob)
    key = Ed25519PrivateKey.from_private_bytes(dpapi(path.read_bytes(), encrypt=False))
    public = key.public_key().public_bytes_raw().hex()
    if args.init:
        print(public)
        return
    if public != manifest.PUBLIC_KEY:
        raise SystemExit("发布密钥与客户端公钥不一致")
    from app_release import VERSION
    installer = ROOT / "dist" / f"Haido-Setup-{VERSION}.exe"
    with installer.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest != Path(str(installer)+".sha256").read_text("ascii").split()[0]:
        raise SystemExit("安装包摘要已变更")
    data = dict(version=VERSION, size=installer.stat().st_size, sha256=digest)
    signature = key.sign(manifest.message(**data))
    data["signature"] = base64.b64encode(signature).decode("ascii")
    raw = (json.dumps(data, indent=2)+"\n").encode("ascii")
    manifest.verify(raw)
    out = installer.parent / manifest.MANIFEST
    out.write_bytes(raw)
    print(out)


if __name__ == "__main__":
    main()
