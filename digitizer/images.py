"""画像の読み込み。ファイル・クリップボード・ドラッグ&ドロップのどれも、PNG か JPEG のバイト列にそろえる。"""
import os

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

MAX_SIDE = 4000         # 長い辺がこれより大きい画像は縮める(色の抽出が数秒を超えないように)
KEEP_FORMATS = {b"png", b"jpeg", b"jpg"}


class ImageError(ValueError):
    pass


def name_filter():
    kinds = {bytes(f).decode("ascii").lower() for f in QImageReader.supportedImageFormats()}
    wanted = [k for k in ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp") if k in kinds]
    return f"画像 ({' '.join('*.' + k for k in wanted)});;すべてのファイル (*)"


def decode(data):
    """バイト列を、白い地の RGB の QImage にする。(画像, 元の形式, 縮めたか)"""
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    kind = bytes(reader.format())
    size = reader.size()
    scaled = size.isValid() and max(size.width(), size.height()) > MAX_SIDE
    if scaled:
        reader.setScaledSize(size.scaled(QSize(MAX_SIDE, MAX_SIDE), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ImageError("画像として読めません。PNG か JPEG などの画像を選んでください。")
    return on_white(image), kind, scaled


def on_white(image):
    """透明な所を白で塗る。"""
    out = QImage(image.size(), QImage.Format.Format_RGB32)
    out.fill(Qt.GlobalColor.white)
    image = QImage(image)
    image.setDevicePixelRatio(1)
    painter = QPainter(out)
    painter.drawImage(0, 0, image)
    painter.end()
    return out


def encode(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ImageError("画像を PNG にできません。")
    return bytes(data)


def read_file(path):
    """(バイト列, 縮めたか)"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise ImageError(f"ファイルを開けません: {e.strerror or e}") from e
    image, kind, scaled = decode(data)
    return (data if kind in KEEP_FORMATS and not scaled else encode(image)), scaled


def from_image(image):
    """クリップボードなどの QImage から。(バイト列, 縮めたか)"""
    if image.isNull():
        raise ImageError("画像がありません。")
    scaled = max(image.width(), image.height()) > MAX_SIDE
    if scaled:
        image = image.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return encode(on_white(image)), scaled


def to_array(image):
    """QImage を (高さ, 幅, 3) の uint8 にする。"""
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :3 * image.width()].reshape(image.height(), image.width(), 3).copy()


def local_paths(mime):
    return [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and os.path.isfile(u.toLocalFile())]
