import math, sys
C = 512
def pent(cx, cy, r, rot):
    return [(cx + r*math.cos(math.radians(rot + 72*i)), cy + r*math.sin(math.radians(rot + 72*i))) for i in range(5)]
def poly(pts, fill):
    return '<polygon points="%s" fill="%s"/>' % (" ".join(f"{x:.1f},{y:.1f}" for x, y in pts), fill)
def art(scale=1.0):
    R_BALL, R_RING, W = 300, 405, 74
    NAVY = "#0B1220"
    out = []
    # ring track + percentage arc (75%)
    out.append(f'<circle cx="{C}" cy="{C}" r="{R_RING}" fill="none" stroke="#ffffff" stroke-opacity="0.13" stroke-width="{W}"/>')
    frac = 0.75
    a0, a1 = -90, -90 + 360*frac
    x0, y0 = C + R_RING*math.cos(math.radians(a0)), C + R_RING*math.sin(math.radians(a0))
    x1, y1 = C + R_RING*math.cos(math.radians(a1)), C + R_RING*math.sin(math.radians(a1))
    out.append(f'<path d="M {x0:.1f} {y0:.1f} A {R_RING} {R_RING} 0 1 1 {x1:.1f} {y1:.1f}" fill="none" '
               f'stroke="url(#arc)" stroke-width="{W}" stroke-linecap="round"/>')
    # ball
    out.append(f'<circle cx="{C}" cy="{C}" r="{R_BALL}" fill="url(#ball)"/>')
    g = [f'<g clip-path="url(#clip)">']
    centre = pent(C, C, 108, -90)
    g.append(poly(centre, NAVY))
    seams = []
    outer_inner = []
    for i, (vx, vy) in enumerate(centre):
        ang = -90 + 72*i
        ox, oy = C + 300*math.cos(math.radians(ang)), C + 300*math.sin(math.radians(ang))
        op = pent(ox, oy, 118, ang + 180)
        g.append(poly(op, NAVY))
        inner = op[0]
        seams.append((vx, vy, inner[0], inner[1]))
        outer_inner.append(op)
    for x0, y0, x1, y1 in seams:
        g.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{NAVY}" stroke-width="18" stroke-linecap="round"/>')
    g.append('</g>')
    out += g
    inner = "\n".join(out)
    if scale != 1.0:
        inner = f'<g transform="translate({C*(1-scale):.1f},{C*(1-scale):.1f}) scale({scale})">{inner}</g>'
    return inner
DEFS = f'''<defs>
<linearGradient id="arc" x1="0" y1="0" x2="1" y2="1">
 <stop offset="0" stop-color="#2EE59D"/><stop offset="0.5" stop-color="#22D3EE"/><stop offset="1" stop-color="#A855F7"/>
</linearGradient>
<radialGradient id="ball" cx="0.38" cy="0.32" r="0.8">
 <stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#C9D3E6"/>
</radialGradient>
<linearGradient id="tile" x1="0" y1="0" x2="1" y2="1">
 <stop offset="0" stop-color="#1B2B4F"/><stop offset="1" stop-color="#0B1220"/>
</linearGradient>
<clipPath id="clip"><circle cx="{C}" cy="{C}" r="300"/></clipPath>
</defs>'''
mode = sys.argv[1]
if mode == "fg":
    body = art()
else:
    body = f'<rect x="0" y="0" width="1024" height="1024" rx="230" fill="url(#tile)"/>' + art(0.84)
print(f'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">{DEFS}{body}</svg>')
