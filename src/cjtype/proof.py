"""Proof text from a specific font binary, never from a system fallback.

Characters missing from the binary's cmap are drawn as a dashed box with a
visible U+ label and reported, so a missing glyph can't pass unnoticed.
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

from .model import format_scalar


def missing_chars(font_path, text: str) -> list[str]:
    cmap = TTFont(str(font_path)).getBestCmap()
    return [format_scalar(ord(ch)) for ch in text if ord(ch) not in cmap and not ch.isspace()]


def render_svg(font_path, text: str, size: float = 96) -> tuple[str, list[str]]:
    font = TTFont(str(font_path))
    cmap = font.getBestCmap()
    glyph_set = font.getGlyphSet()
    upm = font["head"].unitsPerEm
    asc, desc = font["hhea"].ascent, font["hhea"].descent
    scale = size / upm
    x = 0.0
    parts, missing = [], []
    for ch in text:
        name = cmap.get(ord(ch))
        if name is None:
            if ch.isspace():
                x += upm / 2
                continue
            label = format_scalar(ord(ch))
            missing.append(label)
            parts.append(
                f'<g transform="translate({x:g} 0)"><rect x="40" y="40" width="{upm - 80}" '
                f'height="{asc - desc - 80}" fill="none" stroke="red" stroke-dasharray="40 30" '
                f'stroke-width="20"/><text x="{upm / 2:g}" y="{(asc - desc) / 2:g}" '
                f'font-size="{upm / 6:g}" text-anchor="middle" fill="red" '
                f'font-family="monospace">{escape(label)}</text></g>')
            x += upm
            continue
        pen = SVGPathPen(glyph_set)
        glyph_set[name].draw(pen)
        parts.append(f'<path transform="translate({x:g} {asc}) scale(1 -1)" d="{pen.getCommands()}"/>')
        x += glyph_set[name].width
    width, height = max(x, 1) * scale, (asc - desc) * scale
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}" height="{height:g}" '
           f'viewBox="0 0 {max(x, 1):g} {asc - desc}"><rect width="100%" height="100%" fill="white"/>'
           f'<g fill="black">{"".join(parts)}</g></svg>')
    return svg, missing


def render_png(font_path, text: str, out_path, size: int = 96) -> list[str]:
    """Rasterize with FreeType (via Pillow) from the given binary."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("PNG proofs need Pillow: pip install 'cjtype[raster]'") from exc
    missing = missing_chars(font_path, text)
    font = ImageFont.truetype(str(Path(font_path)), size)
    left, top, right, bottom = font.getbbox(text)
    pad = size // 4
    image = Image.new("L", (right + 2 * pad, size + 2 * pad), 255)
    ImageDraw.Draw(image).text((pad, pad), text, font=font, fill=0)
    image.save(out_path)
    return missing
