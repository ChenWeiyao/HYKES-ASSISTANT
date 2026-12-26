"""将透明魄罗原图打包为多尺寸 ICO，重新加载 Windows 图标生成预览。"""
from pathlib import Path
import struct
import sys

from PyQt5.QtCore import QBuffer, QIODevice, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPixmap

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qt_runtime import QApplication
from brand_icon import ICON_PATH, SIZES, icon


def encode(pix):
    side = pix.width()
    if side > 48:
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not pix.save(buffer, "PNG"):
            raise RuntimeError(f"Cannot encode {side}px icon")
        return bytes(buffer.data())
    # 传统小图标采用 32 位 DIB，兼容 Windows 安装器资源。
    image = pix.toImage().convertToFormat(QImage.Format_ARGB32)
    bits = b"".join(image.constScanLine(i).asstring(side * 4) for i in reversed(range(side)))
    mask = bytes(((side + 31) // 32) * 4 * side)
    return struct.pack("<IiiHH6I", 40, side, side * 2, 1, 32, 0, len(bits), 0, 0, 0, 0) + bits + mask


def export():
    source = QImage(str(ROOT / "data" / "poro.png"))
    if (source.isNull() or source.width() != source.height() or
            source.width() < max(SIZES) or not source.hasAlphaChannel()):
        raise ValueError("需要至少 256 像素的正方形透明 PNG 图标")
    source = source.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    dirs = bytearray(struct.pack("<HHH", 0, 1, len(SIZES)))
    payload = bytearray()
    for size in SIZES:
        data = encode(QPixmap.fromImage(source.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        offset = 6 + 16 * len(SIZES) + len(payload)
        dirs.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        payload.extend(data)
    ICON_PATH.write_bytes(dirs + payload)
    art = icon()
    assert sorted(s.width() for s in art.availableSizes()) == list(SIZES)
    for size in SIZES:
        rendered = art.pixmap(size).toImage()
        assert rendered.width() == rendered.height() == size
        assert rendered.pixelColor(0, 0).alpha() == 0
        assert rendered.pixelColor(size // 2, size // 2).alpha() > 240

    image = QPixmap(1280, 454)
    p = QPainter(image)
    for x, color in ((0, "#f3f5fa"), (640, "#10141c")):
        p.fillRect(x, 0, 640, image.height(), QColor(color))
        p.drawPixmap(x + 192, 30, art.pixmap(256))
        center = x + 30
        for size in reversed(SIZES[:-1]):
            p.drawPixmap(center, 370 - size // 2, art.pixmap(size))
            center += size + 14
    p.end()
    output = ROOT / "previews" / "desktop" / "icon.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    if not image.save(str(output), "PNG"):
        raise OSError(f"Cannot write {output}")


if __name__ == "__main__":
    qt = QApplication(["icon-export", "-platform", "offscreen"])
    export()
