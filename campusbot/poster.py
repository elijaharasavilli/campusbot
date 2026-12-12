"""📌 A printable join poster: a big QR code that opens the bot with the college's (or a class's) join link,
the code to type on WhatsApp, and three short steps. A4 at 150 dpi, so it prints sharp."""

from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

W, H = 1240, 1754  # A4 at 150 dpi
INK = (21, 33, 59)
SOFT = (90, 100, 125)
YELLOW = (244, 180, 0)
PAPER = (255, 246, 221)


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    for name in (("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
                 ("Arial Bold.ttf" if bold else "Arial.ttf"), ("arialbd.ttf" if bold else "arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def _center(draw: ImageDraw.ImageDraw, y: int, text: str, font, fill=INK) -> int:
    box = draw.textbbox((0, 0), text, font=font)
    draw.text(((W - (box[2] - box[0])) // 2, y), text, font=font, fill=fill)
    return y + (box[3] - box[1])


def _fit(draw: ImageDraw.ImageDraw, text: str, size: int, bold: bool, width: int):
    """The biggest font (from `size` down) that fits the text in `width` pixels."""
    while size > 20:
        f = _font(size, bold)
        box = draw.textbbox((0, 0), text, font=f)
        if box[2] - box[0] <= width:
            return f
        size -= 4
    return _font(size, bold)


def make_poster(college: str, who: str, url: str, code: str) -> bytes:
    """PNG bytes. `who` is the audience in words ('everyone', 'CSE-B 1st year')."""
    import qrcode

    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 300), fill=YELLOW)
    _center(d, 70, "CampusBot", _font(120, True))
    _center(d, 215, "Every college file, one chat", _font(44))
    y = 360
    y = _center(d, y, college, _fit(d, college, 72, True, W - 160)) + 26
    _center(d, y, f"Join link for: {who}", _fit(d, f"Join link for: {who}", 42, False, W - 160), SOFT)

    qr = qrcode.QRCode(border=2, box_size=10, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    qr.make(fit=True)
    q = qr.make_image(fill_color=INK, back_color="white").convert("RGB").resize((720, 720), Image.NEAREST)
    qx, qy = (W - 720) // 2, 560
    d.rounded_rectangle((qx - 24, qy - 24, qx + 744, qy + 744), radius=36, fill="white", outline=INK, width=6)
    img.paste(q, (qx, qy))

    y = qy + 790
    steps = ["1  Scan the code with your phone camera", "2  Tap START in Telegram",
             "3  Type your ID number. That's it!"]
    for s in steps:
        y = _center(d, y, s, _font(46, True)) + 30
    y += 20
    _center(d, y, f"On WhatsApp: send  join {code}  to the bot", _fit(d, f"On WhatsApp: send join {code} to the bot",
                                                                      40, False, W - 160), SOFT)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
