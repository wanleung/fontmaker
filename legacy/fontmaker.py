"""Draw a Cangjie sample or a custom component recipe as SVG."""
import argparse
from collections import deque
from xml.etree import ElementTree as ET

# Original monoline strokes on a 100-unit square.
STROKES = {
    "a": "M18 10V90H82V10Z M18 49H82",  # 日
    "b": "M20 10H80V86Q80 92 67 88 M20 10V59Q20 78 10 91 M20 36H80 M20 61H80",  # 月
    "d": "M10 35H90 M50 9V92 M50 35Q39 63 9 82 M50 35Q61 61 91 81",  # 木
    "氵": "M23 12L47 24 M12 39L37 49 M18 86Q35 73 55 58",  # E in 淺
    "i": "M10 43L88 31 M46 9Q52 64 79 86Q85 91 91 73 M76 45Q54 74 20 90 M69 10L82 20",  # 戈
    "r": "M12 20H88V81H12Z",  # 口
}
RECIPES = {"ab": "⿰ab", "aa": "⿱aa", "dd": "⿰dd", "ddd": "⿱d⿰dd",
           "aaa": "⿱a⿰aa", "rrr": "⿱r⿰rr",
           "ii": "⿱ii", "eii": "⿰氵⿱ii", "ed": "⿰氵d",
           "raa": "⿰r⿱aa", "da": "⿱da", "dbb": "⿰d⿰bb"}


def draw(recipe):
    tokens = deque(recipe)
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox="0 0 100 100",
                     fill="none", stroke="currentColor", **{"stroke-linejoin": "round"})

    def component(x, y, width, height):
        token = tokens.popleft() if tokens else ""
        if token in STROKES:
            ET.SubElement(svg, "path", d=STROKES[token],
                          transform=f"translate({x} {y}) scale({width/100} {height/100})",
                          **{"stroke-width": "3.5", "vector-effect": "non-scaling-stroke"})
        elif token == "⿰":
            left_width = width * (0.30 if tokens and tokens[0] == "氵" else 0.50)
            component(x, y, left_width, height)
            component(x + left_width, y, width - left_width, height)
        elif token == "⿱":
            component(x, y, width, height/2)
            component(x, y + height/2, width, height/2)
        else:
            raise ValueError(f"Expected a component or layout, found {token or 'end of input'}")

    component(0, 0, 100, 100)
    if tokens:
        raise ValueError("Extra components after the completed glyph")
    return ET.tostring(svg, encoding="unicode")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Sample code AB AA DD DDD AAA RRR RAA DA DBB II EII ED, root A B D I R or auxiliary 氵, or prefix recipe using ⿰ and ⿱")
    args = parser.parse_args()
    code = args.input.lower().strip()
    if code.isascii() and code not in STROKES and code not in RECIPES:
        parser.error("Unknown sample code. Supply an explicit layout to design a glyph.")
    try:
        print(draw(RECIPES.get(code, code)))
    except ValueError as error:
        parser.error(str(error))
