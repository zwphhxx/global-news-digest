"""Regenerate checked-in locators from Natural Earth 1:110m Admin 0 Countries.
Use python3 tools/build_atlas.py ne_110m_admin_0_countries.geojson.
Public domain data from naturalearthdata.com. Only country outlines, no traffic,
weather, military or administrative detail. Coordinates below place labels.
"""
import json
import math
import sys
from pathlib import Path
from html import escape

ROOT = Path(__file__).resolve().parents[1]


def clip(ring, axis, edge, sign):
    result = []
    for a,b in zip(ring[-1:] + ring[:-1], ring):
        inside = (b[axis]-edge)*sign >= 0
        if inside != ((a[axis]-edge)*sign >= 0):
            t = (edge-a[axis]) / (b[axis]-a[axis])
            result.append(tuple(x+t*(y-x) for x,y in zip(a,b)))
        if inside:
            result.append(b)
    return result


def render(place, countries):
    lon,lat,width = place["view"]
    scale = 620/width
    vertical = scale/math.cos(math.radians(lat))

    def point(x,y):
        return round(310+(x-lon)*scale,1),round(185+(lat-y)*vertical,1)

    colors = dict(zip(place["countries"], ["#7fa196", "#dcb89a"]))
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 620 370" width="620" height="370">',
             f'<title>{escape(place["title"])}</title><desc>Natural Earth 1:110m · 国家区位示意</desc>',
             '<rect width="620" height="370" fill="#e4edef"/>']
    seen = set()
    for row in countries:
        code = row['properties']['ADM0_A3']
        geometry = row["geometry"]
        polys = geometry["coordinates"]
        if geometry["type"] == "Polygon":
            polys = [polys]
        for polygon in polys:
            paths = []
            for coords in polygon:
                points = [point(*xy) for xy in coords]
                for spec in [(0,-2,1),(0,622,-1),(1,-2,1),(1,372,-1)]:
                    points = clip(points,*spec)
                    if not points:
                        break
                if len(points) >= 3:
                    paths.append("M"+" ".join(f"{x:.1f},{y:.1f}" for x,y in points)+"Z")
            if paths:
                seen.add(code)
                parts.append(f'<path d="{"".join(paths)}" fill="{colors.get(code,"#dbdad1")}" fill-rule="evenodd" stroke="#faf9f6" stroke-width="1.35" stroke-linejoin="round"/>')
    assert set(colors) <= seen, place["title"]
    parts.append('<g text-anchor="middle" font-family="PingFang SC,Microsoft Yahei,sans-serif" font-size="23">')
    for label,x,y,*offset in place["labels"]:
        px,py = point(x,y)
        focus = label in place["names"]
        if offset:
            end = py+offset[0]
            parts.append(f'<path d="M{px},{py}V{end}" stroke="#273e3a" stroke-width="1.4"/><circle cx="{px}" cy="{py}" r="3.8" fill="#273e3a"/>')
            py = end+(-17 if offset[0]<0 else 17)
        assert len(label)*11 < px < 620-len(label)*11 and 15 < py < 355,(label,px,py)
        color = '#172f2d' if focus else '#496f7b' if label.endswith(('海','洋','湾')) else '#626760'
        parts.append(f'<text x="{px}" y="{py+7:.1f}" font-weight="{600 if focus else 400}" fill="{color}" stroke="#faf9f6" stroke-opacity=".72" stroke-width="3" paint-order="stroke">{escape(label)}</text>')
    return ''.join(parts)+'</g></svg>\n'


if __name__ == '__main__':
    features = json.loads(Path(sys.argv[1]).read_text())["features"]
    for key,place in json.loads((ROOT/"backend/atlas.json").read_text()).items():
        (ROOT/f"frontend/diagrams/atlas-{key}.svg").write_text(render(place,features))
