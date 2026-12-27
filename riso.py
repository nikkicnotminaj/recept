# Gör om ett foto till ett tvåfärgstryck i riso-stil: krämvitt papper, två färger
# med rastrerade prickar i olika vinklar och lite förskjutna, som riktigt tryck.
import math
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

PAPER = (255, 250, 238)

# Två färger per kategori (mörk färg för skuggor, varm färg för mattoner).
# Samma ordning som kategorierna på sidan (.c0 till .c4).
INKS = [
    ((31, 63, 245), (255, 74, 28)),    # c0: kobolt + tomat
    ((31, 63, 245), (255, 143, 199)),  # c1: kobolt + rosa
    ((17, 17, 17), (255, 122, 0)),     # c2: svart + orange
    ((17, 17, 17), (255, 74, 28)),     # c3: svart + tomat
    ((31, 63, 245), (255, 216, 77)),   # c4: kobolt + smörgult
]


def _screen(density, angle, cell):
    """density: L-bild där 255 = full färg. Returnerar en L-mask med runda prickar."""
    w, h = density.size
    big = density.rotate(angle, expand=True, resample=Image.BICUBIC, fillcolor=0)
    bw, bh = big.size
    small = big.resize((max(1, bw // cell), max(1, bh // cell)), Image.BOX)
    s = 3  # rita större och skala ner för mjuka kanter
    out = Image.new("L", (small.width * cell * s, small.height * cell * s), 0)
    d = ImageDraw.Draw(out)
    px = small.load()
    rmax = cell * s * 0.62   # prickens yta följer färgmängden
    for y in range(small.height):
        cy = (y + 0.5) * cell * s
        for x in range(small.width):
            v = px[x, y] / 255
            if v < 0.03:
                continue
            r = rmax * math.sqrt(v)
            cx = (x + 0.5) * cell * s
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    out = out.resize((bw, bh), Image.LANCZOS)
    out = out.rotate(-angle, resample=Image.BICUBIC, fillcolor=0)
    left = (out.width - w) // 2
    top = (out.height - h) // 2
    return out.crop((left, top, left + w, top + h))


def _ink(paper, mask, color):
    layer = Image.composite(Image.new("RGB", paper.size, color), Image.new("RGB", paper.size, (255, 255, 255)), mask)
    return ImageChops.multiply(paper, layer)


def riso(im, palette=0, width=1000, cell=None):
    dark, warm = INKS[palette % len(INKS)]
    im = ImageOps.exif_transpose(im).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    cell = cell or max(4, round(im.width / 170))
    soft = im.filter(ImageFilter.GaussianBlur(cell / 3))
    lum = ImageOps.autocontrast(ImageOps.grayscale(soft), cutoff=1)
    # Mörk färg: skuggor och konturer
    dens_dark = lum.point(lambda v: int(255 * (max(0, (1 - v / 255) - 0.22) / 0.78) ** 1.5))
    # Varm färg: där bilden är varm (lite blått) och inte helt ljus
    r, g, b = soft.split()
    warmth = ImageChops.subtract(r, b, scale=1, offset=0)
    warmth = ImageOps.autocontrast(warmth, cutoff=2)
    mid = lum.point(lambda v: int(255 * min(1, (1 - v / 255) * 1.3 + 0.1)))
    dens_warm = ImageChops.multiply(warmth, mid).point(lambda v: int(v * 0.85))
    paper = Image.new("RGB", im.size, PAPER)
    out = _ink(paper, _screen(dens_warm, 75, cell), warm)
    m = _screen(dens_dark, 15, cell)
    m = ImageChops.offset(m, 2, 1)  # lite feltryck, som riktig riso
    out = _ink(out, m, dark)
    return out


if __name__ == "__main__":
    import sys
    src = Image.open(sys.argv[1])
    for p in range(len(INKS)):
        riso(src, p).save(sys.argv[2].replace(".jpg", f"_{p}.jpg"), quality=88)
