from functools import lru_cache
from math import cos, sin
from pathlib import Path

from nicegui import ui

ASSETS = Path(__file__).parent / "assets"


@lru_cache
def svg(name):
    return (ASSETS / f"{name}.svg").read_text().split("-->")[-1]


def icon(name, classes=""):
    return ui.html(svg(name), sanitize=False).classes("glyph " + classes)


def logo():
    ui.html(
        """<svg viewBox="0 0 44 44" width="40" height="40"><defs>
    <linearGradient id="foil" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#bc97ff"/><stop offset=".5" stop-color="#8151ff"/><stop offset="1" stop-color="#4034dc"/></linearGradient></defs>
    <path d="M10 3H29C44 3 45 24 29 27L19 29L14 38L2 42Z" fill="url(#foil)"/>
    <path d="M10 3L23 16L8 18Z" fill="#b794ff"/><path fill="#3220bc" d="M3 40L10 17L25 18Z"/>
    <path fill="#eceaff" d="M15 14H27Q32 17 25 20L11 24Z"/>
    <path d="M26 20L42 40H27L16 25Z" fill="url(#foil)"/></svg>""",
        sanitize=False,
    ).classes("mark")


@lru_cache
def wave():
    paths = []
    for i in range(58):
        t = i / 57
        d = f"M0 {155 - 90 * t} C180 {132 - 180 * t} 240 {28 + 260 * t} 450 {112 - 6 * t} S675 {5 + 210 * t} 810 {95 - 110 * t} S970 {42 - 80 * t} 1100 {90 + 65 * t}"
        paths.append(
            f'<path d="{d}" stroke="url(#line)" stroke-width=".95" opacity="{0.36 + 0.24 * cos(i * 0.24)}"/>'
        )
    for i in range(96):
        x = 410 + (i * 107) % 690
        y = 96 + sin(i * 2) * 68 + cos(i * 0.44) * 34
        paths.append(
            f'<circle cx="{x}" cy="{y}" r="{0.55 + i % 4 * 0.35}" fill="var(--star)" opacity=".7"/>'
        )
    for x, y in ((470, 106), (636, 48), (821, 95), (950, 36), (1030, 100)):
        paths.append(
            f'<circle cx="{x}" cy="{y}" r="16" fill="url(#glow)"/><circle cx="{x}" cy="{y}" r="3.2" fill="white"/>'
        )
    return (
        """<svg viewBox="0 0 1100 280" width="100%" height="100%" preserveAspectRatio="none" fill="none">
    <defs><linearGradient id="line"><stop stop-color="#7653fa" stop-opacity="0"/><stop offset=".39" stop-color="#7653fa" stop-opacity=".12"/><stop offset=".68" stop-color="#8965ff"/><stop offset=".9" stop-color="var(--end)"/><stop offset="1" stop-color="#895cff"/></linearGradient>
    <radialGradient id="glow"><stop stop-color="white"/><stop offset="1" stop-color="#9f79ff" stop-opacity="0"/></radialGradient></defs>"""
        + "".join(paths)
        + "</svg>"
    )
