"""Build the selected Pride T mark at app sizes without losing sharp edges."""
from pathlib import Path
from PIL import Image, ImageDraw

output = Path(__file__).resolve().parents[1] / 'staff-app'
for kind, accent in [('team', '#ffbd58'), ('owner', '#b8afff'), ('kiosk', '#81dcba')]:
    # Full-bleed background lets macOS and Android apply their own icon mask.
    icon = Image.new('RGB', (1024, 1024), accent)
    draw = ImageDraw.Draw(icon)
    # Quiet tonal depth behind the mark; the T remains a simple flat silhouette.
    rgb = tuple(int(accent[index:index + 2], 16) for index in (1, 3, 5))
    for y in range(1024):
        shade = 1 - .16 * y / 1023
        draw.line((0, y, 1023, y), fill=tuple(round(channel * shade) for channel in rgb))
    draw.polygon([(246, 280), (778, 280), (778, 432), (588, 432),
                  (588, 748), (436, 748), (436, 432), (246, 432)], fill='#fff8ed')
    pride = ('#e52337', '#ff8b23', '#ffda28', '#28a856', '#2877d9', '#8737c8')
    for index, color in enumerate(pride):
        top = 580 + index * 28
        draw.rectangle((436, top, 588, top + 27), fill=color)
    for size in (192, 512):
        icon.resize((size, size), Image.Resampling.LANCZOS).save(output / f'{kind}-{size}.png')
