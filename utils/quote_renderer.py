import io
import os
import unicodedata
from PIL import Image, ImageDraw, ImageFont, ImageOps
import config


class FontChain:
    def __init__(self, size: int, bold: bool = False):
        self.fonts: list[tuple[ImageFont.FreeTypeFont, bytes]] = []
        self._cache: dict[str, tuple[ImageFont.FreeTypeFont, str]] = {}

        custom = config.FONT_BOLD_PATH if bold else config.FONT_REGULAR_PATH
        candidates: list[tuple[str, int]] = []
        if custom:
            candidates.append((custom, 0))

        if bold:
            candidates += [
                ("C:/Windows/Fonts/segoeuib.ttf", 0),
                ("C:/Windows/Fonts/cambria.ttc", 1),   # Cambria Math (fancy Unicode fonts)
                ("C:/Windows/Fonts/cambria.ttc", 0),
                ("C:/Windows/Fonts/seguisym.ttf", 0),  # Symbols / small caps / aesthetic chars
                ("C:/Windows/Fonts/YuGothB.ttc", 0),   # Japanese / CJK (e.g. 灰)
                ("C:/Windows/Fonts/msyhbd.ttc", 0),    # Chinese / CJK bold
                ("C:/Windows/Fonts/malgunbd.ttf", 0),  # Korean
                ("C:/Windows/Fonts/NirmalaB.ttf", 0),  # Hindi / Bengali / Indic
                ("C:/Windows/Fonts/arialbd.ttf", 0),
                ("/usr/share/fonts/noto/NotoSans-Bold.ttf", 0),
                ("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", 0),
                ("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", 0),
            ]
        else:
            candidates += [
                ("C:/Windows/Fonts/segoeui.ttf", 0),
                ("C:/Windows/Fonts/cambria.ttc", 1),
                ("C:/Windows/Fonts/cambria.ttc", 0),
                ("C:/Windows/Fonts/seguisym.ttf", 0),
                ("C:/Windows/Fonts/YuGothM.ttc", 0),
                ("C:/Windows/Fonts/msyh.ttc", 0),
                ("C:/Windows/Fonts/malgun.ttf", 0),
                ("C:/Windows/Fonts/Nirmala.ttf", 0),
                ("C:/Windows/Fonts/arial.ttf", 0),
                ("/usr/share/fonts/noto/NotoSans-Regular.ttf", 0),
                ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", 0),
                ("/usr/share/fonts/TTF/DejaVuSans.ttf", 0),
            ]

        for path, idx in candidates:
            if path and os.path.exists(path):
                try:
                    f = ImageFont.truetype(path, size=size, index=idx)
                    notdef = bytes(f.getmask("\u0378"))
                    self.fonts.append((f, notdef))
                except Exception:
                    continue

        if not self.fonts:
            f = ImageFont.load_default(size=size)
            self.fonts.append((f, bytes(f.getmask("\u0378"))))

        self.primary = self.fonts[0][0]
        self.ascent, self.descent = self.primary.getmetrics()
        self.line_height = self.ascent + self.descent

    def _resolve_char(self, ch: str) -> tuple[ImageFont.FreeTypeFont, str]:
        if ch in self._cache:
            return self._cache[ch]

        if ch.isspace():
            res = (self.primary, ch)
            self._cache[ch] = res
            return res

        for font, notdef in self.fonts:
            mask = bytes(font.getmask(ch))
            if mask and mask != notdef:
                res = (font, ch)
                self._cache[ch] = res
                return res

        # Fallback: normalize unsupported fancy Unicode letters to readable text
        norm = unicodedata.normalize("NFKC", ch)
        if norm and norm != ch:
            res = (self.primary, norm)
        else:
            res = (self.primary, ch)

        self._cache[ch] = res
        return res

    def split_runs(self, text: str) -> list[tuple[ImageFont.FreeTypeFont, str]]:
        runs: list[tuple[ImageFont.FreeTypeFont, str]] = []
        for ch in text:
            if unicodedata.category(ch) == "Cf":
                continue
            font, out_ch = self._resolve_char(ch)
            if runs and runs[-1][0] is font:
                runs[-1] = (font, runs[-1][1] + out_ch)
            else:
                runs.append((font, out_ch))
        return runs

    def measure_width(self, text: str) -> float:
        return sum(font.getlength(part) for font, part in self.split_runs(text))

    def draw_line(self, draw: ImageDraw.ImageDraw, x: float, top_y: float, text: str, fill):
        baseline_y = top_y + self.ascent
        curr_x = x
        for font, part in self.split_runs(text):
            draw.text((curr_x, baseline_y), part, font=font, fill=fill, anchor="ls")
            curr_x += font.getlength(part)


def wrap_text(text: str, font_chain: FontChain, max_width: float) -> list[str]:
    lines = []
    for paragraph in text.splitlines():
        if not paragraph.strip():
            lines.append("")
            continue
        words = paragraph.split(" ")
        current = ""
        for word in words:
            test = f"{current} {word}".strip()
            if font_chain.measure_width(test) <= max_width:
                current = test
            else:
                if current:
                    lines.append(current)
                if font_chain.measure_width(word) > max_width:
                    chunk = ""
                    for ch in word:
                        if font_chain.measure_width(chunk + ch) <= max_width:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    current = chunk
                else:
                    current = word
        if current:
            lines.append(current)
    return lines or [""]


def create_quote_sticker(name: str, text: str, pfp_bytes: bytes | None, sender_id: int) -> io.BytesIO:
    max_canvas_w = 1024
    min_canvas_w = 640
    margin = 14
    pfp_size = 116
    gap = 20
    pad_x = 38
    pad_y = 26
    radius = 38

    name_chain = FontChain(44, bold=True)
    text_chain = FontChain(52, bold=False)
    name_color = config.NAME_COLORS[abs(sender_id) % len(config.NAME_COLORS)]

    bubble_x = margin + pfp_size + gap
    max_inner_w = max_canvas_w - bubble_x - margin - (pad_x * 2)

    display_name = name
    while name_chain.measure_width(display_name) > max_inner_w and len(display_name) > 3:
        display_name = display_name[:-2] + "…"

    name_w = name_chain.measure_width(display_name)
    name_h = name_chain.line_height

    wrapped = wrap_text(text, text_chain, max_inner_w)
    max_line_w = max((text_chain.measure_width(line) for line in wrapped), default=0)

    line_spacing = 12
    name_gap = 12
    text_block_h = (text_chain.line_height * len(wrapped)) + line_spacing * max(0, len(wrapped) - 1)

    bubble_w = int(max(name_w, max_line_w, 220) + (pad_x * 2))
    bubble_h = int(pad_y + name_h + name_gap + text_block_h + pad_y)

    # Crop tightly to actual content width so short quotes stay large and legible
    content_w = bubble_x + bubble_w + margin
    canvas_w = min(max_canvas_w, max(min_canvas_w, content_w))
    canvas_h = max(bubble_h + (margin * 2), pfp_size + (margin * 2))

    img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bx1 = bubble_x
    by1 = canvas_h - margin - bubble_h
    bx2 = bx1 + bubble_w
    by2 = canvas_h - margin

    draw.rounded_rectangle(
        [bx1, by1, bx2, by2],
        radius=radius,
        fill=config.BUBBLE_BG,
        outline=config.BUBBLE_BORDER,
        width=2,
    )
    tail = [(bx1 + 2, by2 - 34), (bx1 - 16, by2), (bx1 + 30, by2 - 1)]
    draw.polygon(tail, fill=config.BUBBLE_BG)

    curr_y = by1 + pad_y
    name_chain.draw_line(draw, bx1 + pad_x, curr_y, display_name, fill=name_color)
    curr_y += name_h + name_gap

    for line in wrapped:
        text_chain.draw_line(draw, bx1 + pad_x, curr_y, line, fill=config.TEXT_COLOR)
        curr_y += text_chain.line_height + line_spacing

    pfp_x = margin
    pfp_y = canvas_h - margin - pfp_size
    if pfp_bytes:
        pfp_img = Image.open(io.BytesIO(pfp_bytes)).convert("RGBA")
        pfp_img = ImageOps.fit(pfp_img, (pfp_size, pfp_size), method=Image.Resampling.LANCZOS)
        mask = Image.new("L", (pfp_size, pfp_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, pfp_size - 1, pfp_size - 1), fill=255)
        img.paste(pfp_img, (pfp_x, pfp_y), mask)
    else:
        draw.ellipse((pfp_x, pfp_y, pfp_x + pfp_size, pfp_y + pfp_size), fill=name_color)
        initial = (unicodedata.normalize("NFKC", name[:1]) or "?").upper()
        init_chain = FontChain(52, bold=True)
        iw = init_chain.measure_width(initial)
        ih = init_chain.line_height
        init_chain.draw_line(
            draw,
            pfp_x + (pfp_size - iw) / 2,
            pfp_y + (pfp_size - ih) / 2,
            initial,
            fill=(255, 255, 255, 255),
        )

    # Scale so the longest edge is exactly 512px (Telegram WebP sticker spec)
    scale = 512 / max(canvas_w, canvas_h)
    final_size = (max(1, int(round(canvas_w * scale))), max(1, int(round(canvas_h * scale))))
    img = img.resize(final_size, Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="WEBP")
    out.name = "quote.webp"
    out.seek(0)
    return out