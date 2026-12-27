# Lägger en lätt zine-känsla på en akvarell: rastrerade prickar i kategorins färg
# i de mörka partierna (lite feltryck), papperskorn och en krämvit papperston.
import random
from PIL import Image, ImageChops, ImageFilter, ImageOps
from riso import _screen, _ink

# Tryckfärg per kategori (samma ordning som .c0 till .c4 på sidan)
INK = [(255, 74, 28), (31, 63, 245), (255, 122, 0), (255, 74, 28), (31, 63, 245)]
PAPER = (255, 250, 238)


def zine(im, palette=0, width=1200, strength=0.3):
    im = ImageOps.exif_transpose(im).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    # Vitt blir krämvitt papper
    out = ImageChops.multiply(im, Image.new("RGB", im.size, PAPER))
    # Rasterprickar i tryckfärgen där bilden är mörk, lite förskjutna
    cell = max(5, round(im.width / 150))
    lum = ImageOps.grayscale(im.filter(ImageFilter.GaussianBlur(cell / 2)))
    dens = lum.point(lambda v: int(255 * max(0.0, (1 - v / 255) - 0.15) / 0.85 * strength * 2.2))
    dots = ImageChops.offset(_screen(dens, 22, cell), 3, 2)
    out = _ink(out, dots.point(lambda v: int(v * 0.55)), INK[palette % len(INK)])
    # Papperskorn
    rnd = random.Random(7)
    noise = Image.frombytes("L", (im.width // 2, im.height // 2),
                            bytes(rnd.randint(243, 255) for _ in range((im.width // 2) * (im.height // 2))))
    noise = noise.resize(im.size, Image.BILINEAR).convert("RGB")
    return ImageChops.multiply(out, noise)


if __name__ == "__main__":
    import sys
    zine(Image.open(sys.argv[1]), int(sys.argv[3]) if len(sys.argv) > 3 else 0).save(sys.argv[2], quality=88)
