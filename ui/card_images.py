"""Shrink card images for Gemini. QImage is safe to use off the main thread."""

from __future__ import annotations

import base64

from aqt.qt import QBuffer, QByteArray, QColor, QImage, QImageReader, QIODevice, QPainter, Qt

MAX_SIDE = 768  # Longest side, in pixels
JPEG_QUALITY = 75


def _reader(path: str) -> QImageReader:
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)  # File extensions are often wrong.
    reader.setAutoTransform(True)
    return reader


def can_read_image(path: str) -> bool:
    """Check the file's header only, which is quick enough for the main thread."""
    reader = _reader(path)
    return reader.canRead() and reader.size().isValid()


def _prepare(path: str) -> bytes:
    """Return the image as a small JPEG, or nothing if it can't be read."""
    reader = _reader(path)
    size = reader.size()
    if max(size.width(), size.height()) > MAX_SIDE:
        reader.setScaledSize(size.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return b""

    # Diagrams often have see-through backgrounds, which JPEG would turn black.
    flat = QImage(image.size(), QImage.Format.Format_RGB32)
    flat.fill(QColor("white"))
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    return bytes(data) if flat.save(buffer, "JPEG", JPEG_QUALITY) else b""


def load_images(paths: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """Return (MIME type, base64 data) for each image that could be read."""
    prepared = [_prepare(path) for path in paths]
    return tuple(("image/jpeg", base64.b64encode(jpeg).decode("ascii")) for jpeg in prepared if jpeg)
