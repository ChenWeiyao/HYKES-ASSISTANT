"""第三方线路只负责传输。安装包名称、仓库和签名公钥都由客户端固定。"""
import base64
import json
import re

PUBLIC_KEY = "7c874964ac8e360b2a0d217647fabc9f73a79f3cc45c64e7248d07f9be54760f"
MANIFEST = "Haido-Update.json"
MAX_SIZE = 256 * 1024 * 1024
VERSION_RE = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")
_CONTEXT = b"ChenWeiyao/HYKES-ASSISTANT/HaidoOpen/windows-x64/stable/v1\n"


def message(version, size, sha256):
    if not (isinstance(version, str) and VERSION_RE.fullmatch(version)
            and type(size) is int and 0 < size <= MAX_SIZE
            and isinstance(sha256, str) and re.fullmatch("[0-9a-f]{64}", sha256)):
        raise ValueError("更新信息格式不正确")
    return _CONTEXT + f"{version}\n{size}\n{sha256}\n".encode("ascii")


def verify(raw):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict) or set(doc) != {"version", "size", "sha256", "signature"}:
        raise ValueError("更新清单格式不正确")
    signature = doc.pop("signature")
    if not isinstance(signature, str):
        raise ValueError("缺少更新签名")
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC_KEY))
    try:
        key.verify(base64.b64decode(signature, validate=True), message(**doc))
    except InvalidSignature as exc:
        raise ValueError("更新签名无效") from exc
    return doc
