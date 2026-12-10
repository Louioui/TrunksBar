"""Build the staff app icons from simple Trunks brand geometry."""
from pathlib import Path
from PIL import Image, ImageDraw

output = Path(__file__).resolve().parents[1] / 'staff-app'
for kind, accent in [('team', '#ffbd58'), ('owner', '#b8afff'), ('kiosk', '#81dcba')]:
    icon = Image.new('RGB', (512, 512), '#09090d')
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((92, 92, 420, 420), radius=62, outline=accent, width=12)
    draw.rectangle((162, 155, 350, 195), fill=accent)
    draw.rectangle((235, 190, 277, 328), fill=accent)
    if kind == 'team':
        draw.ellipse((302, 290, 362, 350), fill='#09090d', outline=accent, width=8)
        draw.line((332, 300, 332, 320, 345, 328), fill=accent, width=6)
    elif kind == 'owner':
        draw.polygon([(310, 318), (310, 292), (325, 306), (336, 288), (348, 306), (363, 292), (363, 318)], fill=accent)
    else:
        for x in (316, 332, 348):
            draw.arc((x - 15, 288, x + 15, 348), -70, 70, fill=accent, width=5)
    for size in (192, 512):
        icon.resize((size, size), Image.Resampling.LANCZOS).save(output / f'{kind}-{size}.png')
