"""Create web-sized photographer images, preserving the original ZIP."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from PIL import Image, ImageOps

root = Path(__file__).resolve().parents[1]
output = root / 'assets' / 'photography'
output.mkdir(exist_ok=True)
with ZipFile(root / 'TRUNKS-BAR-PHOTOS.zip') as archive:
    for entry in archive.namelist():
        if not entry.lower().endswith('.jpg'):
            continue
        photo = ImageOps.exif_transpose(Image.open(BytesIO(archive.read(entry)))).convert('RGB')
        name = Path(entry).stem.lower().lstrip('_')
        for label, size in [('small', 640), ('large', 1600)]:
            resized = photo.copy()
            resized.thumbnail((size, size))
            resized.save(output / f'{name}-{label}.webp', 'WEBP', quality=84, method=6)
print('Prepared responsive WebP photos without EXIF metadata.')
