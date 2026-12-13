"""Write the two synthetic layouts to stdout as a self-contained SVG."""
from autocad_pv_mcp.drawing import demo
from autocad_pv_mcp.layout import compare

plans = compare(demo(), 1134, 1762, 450, 600, 300, 20, 40)
print('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 506">')
print('<rect width="1160" height="506" rx="18" fill="#0b2132"/>')
print('<g font-family="Arial, sans-serif" fill="#eafffb">')
print('<text x="42" y="46" font-size="21" letter-spacing="3">PV   /   LAYOUT STUDY</text>')
print('<text x="1118" y="46" text-anchor="end" font-size="20">245 m²   ·   450 Wp</text>')
for i, plan in enumerate(plans):
    start = 42 + 560 * i
    print(f'<g transform="translate({start} 382) scale(.024 -.024)">')
    for layer, pts in plan.outlines():
        points = " ".join(f"{x:g},{y:g}" for x, y in pts)
        fill, border = {"PV-ROOF": ("#17394c", "#b2cbdb"), "PV-EXCLUDE": ("#ffae65", "#ffae65"),
                        "PV-MODULE": ("#58e2ca", "#17394c")}[layer]
        print(f'<polygon points="{points}" fill="{fill}" stroke="{border}" stroke-width="85"/>')
    print("</g>")
    print(f'<text x="{start}" y="429" font-size="25">{plan.orientation.title()}</text>')
    print(f'<text x="{start + 504}" y="429" font-size="25" text-anchor="end" fill="#58e2ca">'
          f'{len(plan.origins)} modules  ·  {plan.summary()["dc_kwp"]:.1f} kWp</text>')
print('<rect x="42" y="461" width="14" height="14" fill="#ffae65"/>')
print('<text x="68" y="475" font-size="18">Keep-out zones</text>')
print('<text x="1118" y="475" text-anchor="end" font-size="18">Synthetic example   /   2D</text>')
print("</g></svg>")
