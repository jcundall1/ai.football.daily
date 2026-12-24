"""Make the images that never change: every kit, the pitch backgrounds and the follow slide.

Run `python -m bot artwork` after changing a kit in clubs.py or a colour, name or handle in config.py.
"""
from PIL import Image, ImageDraw

from . import clubs, config
from .cards import ASSETS, FLOOR, H, MARGIN, SIZE, TABLE_STEP, TABLE_TOP, W, WIDTH, box, fit, font, paragraph, text_fit

KIT_SIZE = 420  # the largest size used; slides shrink it


def shirt(kit, size):
    scale = 4  # drawn large, then shrunk for smooth edges
    side = 100 * scale

    def points(pairs):
        return [(x * scale, y * scale) for x, y in pairs]
    outline = points([(27, 10), (39, 6), (44, 13), (50, 15), (56, 13), (61, 6), (73, 10), (97, 34), (83, 49),
                      (75, 42), (76, 94), (24, 94), (25, 42), (17, 49), (3, 34)])
    mask = Image.new("L", (side, side))
    ImageDraw.Draw(mask).polygon(outline, fill=255)
    cloth = Image.new("RGB", (side, side), kit.main)
    draw = ImageDraw.Draw(cloth)

    def block(left, top, right, bottom, colour=kit.mark):
        draw.rectangle((left * scale, top * scale, right * scale - 1, bottom * scale - 1), fill=colour)
    if kit.pattern == "stripes":
        for x in range(-2, 100, 16):
            block(x, 0, x + 8, 100)
    elif kit.pattern == "pinstripes":
        for x in range(2, 100, 8):
            block(x, 0, x + 1.5, 100)
    elif kit.pattern == "hoops":
        for n, y in enumerate(range(22, 94, 8)):
            block(0, y, 100, y + 2.5, (kit.mark, kit.trim)[n % 2])
    elif kit.pattern == "check":
        for x in range(0, 100, 12):
            for y in range(0, 100, 12):
                if (x + y) // 12 % 2:
                    block(x, y, x + 12, y + 12)
    elif kit.pattern == "sleeves":
        draw.polygon(points([(27, 8), (25, 42), (17, 52), (0, 34)]), fill=kit.mark)
        draw.polygon(points([(73, 8), (75, 42), (83, 52), (100, 34)]), fill=kit.mark)
    elif kit.pattern == "sash":
        draw.polygon(points([(64, 6), (76, 6), (76, 16), (30, 94), (24, 94), (24, 74)]), fill=kit.mark)
        draw.polygon(points([(76, 10), (76, 28), (38, 94), (28, 94)]), fill=kit.trim)
    elif kit.pattern == "yoke":
        block(27, 0, 73, 28)
    elif kit.pattern == "centre":
        block(45, 0, 50, 100)
        block(50, 0, 55, 100, "#CDEEFF")
    draw.polygon(points([(37, 3), (43, 16), (50, 19), (57, 16), (63, 3)]), fill=kit.trim)
    if kit.trim != kit.main:
        draw.line(points([(3, 34), (17, 49)]), fill=kit.trim, width=8 * scale)
        draw.line(points([(97, 34), (83, 49)]), fill=kit.trim, width=8 * scale)
    # An ink outline keeps each shirt visible on a background of the same colour
    draw.line(outline + outline[:2], fill=config.INK, width=2 * scale, joint="curve")
    result = Image.new("RGBA", (side, side))
    result.paste(cloth, (0, 0), mask)
    return result.resize((size, size), Image.LANCZOS)


def pitch():
    image = Image.new("RGB", SIZE, config.PITCH[0])
    draw = ImageDraw.Draw(image)
    for n in range(1, 10, 2):
        draw.rectangle((0, n * H / 10, W, (n + 1) * H / 10), fill=config.PITCH[1])
    middle = FLOOR / 2
    draw.line((0, middle, W, middle), fill=config.LINES, width=6)
    draw.ellipse((W / 2 - 300, middle - 300, W / 2 + 300, middle + 300), outline=config.LINES, width=6)
    return named(image)


def table():
    """Mown stripes that line up with 20 rows, dark relegation places and a line under the top four."""
    image = Image.new("RGB", SIZE, config.PITCH[0])
    draw = ImageDraw.Draw(image)
    for n in range(20):
        y = TABLE_TOP + TABLE_STEP * n
        shade = config.INK if n >= 17 else config.PITCH[(n + 1) % 2]
        draw.rectangle((0, y, W, y + TABLE_STEP - 1), fill=shade)
    y = TABLE_TOP + TABLE_STEP * 4
    draw.line((0, y, W, y), fill=config.WHITE, width=4)
    return named(image)


def named(image):
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, FLOOR, W, H), fill=config.PITCH[0])
    draw.text((MARGIN, FLOOR + 40), config.BRAND, font=font("Black", 32), fill=config.WHITE, anchor="lm")
    return image


def follow():
    image = pitch()
    draw = ImageDraw.Draw(image)
    face, lines = fit(draw, "Get the scores after every matchday", "Black", 160, 90, 4)
    paragraph(draw, 90, face, lines, config.WHITE, 1.06)
    box(draw, (MARGIN, 890, W - MARGIN, 1150))
    draw.text((W / 2, 965), "Follow", font=font("Medium", 50), fill=config.INK, anchor="mm")
    text_fit(draw, (W / 2, 1065), config.HANDLE, "Black", 94, WIDTH - 60, config.INK, "mm")
    return image


def everything():
    """Every ready-made image, as {file in assets/: image}."""
    images = {f"kits/{clubs.file_name(kit)}.png": shirt(kit, KIT_SIZE) for kit in clubs.all_kits()}
    return {**images, "pitch.png": pitch(), "table.png": table(), "follow.jpg": follow()}


def make():
    (ASSETS / "kits").mkdir(exist_ok=True)
    for old in (ASSETS / "kits").glob("*.png"):
        old.unlink()
    images = everything()
    for name, image in images.items():
        image.save(ASSETS / name, **({"quality": 92} if name.endswith("jpg") else {"optimize": True}))
    print(f"Made {len(images)} images in {ASSETS}")
