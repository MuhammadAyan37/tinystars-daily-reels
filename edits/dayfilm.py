"""Come spend a day with us: a 32-second film of one day at Tiny Stars Daycare, dressed in the website's own look.

The most-viewed films of this kind all work the same way: the title is on screen from the first frame over something
moving, the day runs in order with the time above each activity, and nothing outstays two or three seconds. This one
does that in the daycare's own theme (tinystars.ca): the hero's deep purple sky, rounded gold stars, white clouds
with a blue rim, and Inter ExtraBold.

  hook      a trike glides past the playhouse, then a balance bike rides straight at the camera, under the title
  8:30 AM   Morning play: busy boards, the play kitchen, then four quick looks around the room
  9:30 AM   Bottles & books: the infant room
  10:15 AM  Circle time
  10:45 AM  Music & movement
  12:00 PM  Lunch time: the cart arrives, and everybody eats
  2:30 PM   Outside play: the turf yard, balance bikes and trikes (the song's last chorus)
  end       the website's sky: logo, the tagline, "Book a tour" landing on the song's final hit

Each new part of the day arrives through a bank of clouds that rises across the picture with the purple sky behind
it. The song is "Children" by BombinSound (Pixabay), 152 BPM; every cut lands on its beat.

Only the blurred working copies from blur.py are ever read here, so no effect can touch an unblurred face.

Usage: python -I edits/dayfilm.py [--tv | --all] [--song NAME [--remix]] [--audio] [--stills t t ...]
  -> exports/day_reel.mp4 and day_cover.jpg (1080x1920), exports/day_tv.mp4 (1920x1080, full screen)
     (no flag makes the phone version, --tv the TV one, --all both)
     --song bright | piano | big uses another song (its files are day_reel_bright.mp4 and so on); with --remix the
     song goes under the picture already rendered, which is copied as it is
"""
import gc
import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy.ndimage import minimum_filter1d, uniform_filter1d

sys.path.insert(0, str(Path(__file__).resolve().parent))
import updates as U  # noqa: E402  (the footage reader, the camera and the grade; it also sets the frame size)
from lib import (FPS, ROOT, blit, clamp01, decode, ease_in_out, ease_out_back, ease_out_cubic, encode,  # noqa: E402
                 hash01, lettering, logo_image, loudness_normalise, phone_copy, remux, render_frames, rise,
                 rounded_mask, to_sprite)

FMT, W, H = U.FMT, U.W, U.H
EXPORTS = ROOT / "exports"
FONTS = ROOT / "brand" / "fonts"
OUT = {"phone": "day_reel", "feed": "day_feed", "tv": "day_tv"}[FMT]

# the website's colours (measured from tinystars.ca)
SKY = (86, 0, 113)          # the hero's purple
SKY_DEEP = (62, 0, 86)
GOLD = (255, 205, 48)
AMBER = (242, 168, 7)       # the gold the site sets "Tiny Stars" in
RIM = (112, 170, 240)       # the blue line around its clouds
WHITE = (255, 255, 255)

# ---------- the song ----------
# The picture is cut on the grid of the first song, "Children" by BombinSound: 152 BPM, measured from the file.
BEAT = 0.3947173
HIT = 72
TOTAL_BEATS = 80
# Another song can go under the same picture. It is stretched a few percent, pitch kept, until `per` of its beats last
# one film beat (3 song beats to 4 film beats for a song near 114 BPM, 5 to 8 near 95 BPM). Then every cut still lands
# on one of its beats or half-beats, and the parts chosen below put its own ending on the hit at film beat 72.
#   beat    seconds per beat, measured in the file
#   first   its first downbeat in seconds, measured in the song as it is used (after the stretch)
#   parts   (first film beat, first song beat, film beats): which part of the song plays where
#   shift   semitones that move the chimes into the song's key
#   notes   the pops, in its key (Hz): the title, the bike arriving, the two that mark the times, the final hit
SONGS = {
    # the title plays over the end of a quiet opening, the band comes in with the morning, and outside play jumps to
    # the last chorus, which runs into the final hit (song beat 208)
    "children": dict(file="children_bombinsound_490552.mp3", beat=0.3947173, first=-0.0920756, per=1.0,
                     parts=[(0, 8, 8), (8, 16, 48), (56, 192, 24)],
                     shift=0, notes=(660.0, 988.0, 880.0, 784.0, 1046.5)),
    # bright guitar pop in D, 120 BPM: the end of its opening under the title (its own drum fill brings the band in
    # with the morning), outside play on the last three bars of the final chorus, and its last chord as the hit
    "bright": dict(file="uplifting_jonasblakewood_513147.mp3", beat=0.5, first=0.1555, per=0.75,
                   parts=[(0, 34, 56), (56, 356, 16), (72, 384, 8)],
                   shift=-5, notes=(660.0, 988.0, 880.0, 784.0, 1174.66)),
    # gentle piano in E, 116 BPM: piano alone under the title, a light beat joins with the morning, outside play on
    # the last three bars before that beat stops, which it does on the hit, leaving the piano
    "piano": dict(file="childhood_nostalgia_albangogh_141839.mp3", beat=60 / 115.98, first=0.2973, per=0.75,
                  parts=[(0, 58, 56), (56, 176, 24)],
                  shift=-3, notes=(659.26, 987.77, 880.0, 830.61, 1318.51)),
    # big and cinematic in E, 92 BPM: its low boom on the first frame and a held breath under the title (two beats of
    # the quiet tail play twice to fill it), the full band drops in with the morning, and its final boom is the hit
    "big": dict(file="uplifting_positive_kulakovka_614903.mp3", beat=60 / 92.0, first=0.6714, per=0.625,
                parts=[(0, 64, 4.8), (4.8, 66, 3.2), (8, 68, 64), (72, 220, 8)],
                shift=-3, notes=(659.26, 987.77, 880.0, 830.61, 1318.51)),
}
SONG = sys.argv[sys.argv.index("--song") + 1] if "--song" in sys.argv else "children"
if SONG not in SONGS:
    raise SystemExit(f"--song must be one of: {', '.join(SONGS)}")
BASE = OUT  # the rendered picture; another song's files carry its name after it
if SONG != "children":
    OUT = f"{OUT}_{SONG}"
MUSIC_RMS = 0.134  # the level every song is set to under the effects (the first song's own, from its file)


def bt(k):
    return k * BEAT


# ---------- what the film shows ----------
# start: seconds into the clip; speed: 1 = real time; zoom (start, end); center: (x, y) as fractions of the frame;
# steady: how hard to smooth a handheld camera; punch: a small push on the cut; per-format overrides under "tv"
# (nearly every clip is vertical, so the TV version shows a band across each one, placed on what is happening).
SHOTS = [
    dict(key="trike", clip="IMG_9403", start=0.15, beats=4, zoom=(1.12, 1.17), center=(0.6, 0.43), steady=8,
         tv=dict(zoom=(1.05, 1.1), center=(0.55, 0.5))),
    dict(key="arrive", clip="IMG_9402", start=1.1, beats=4, zoom=(1.24, 1.3), center=(0.55, 0.6), steady=8, punch=0.05,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.62))),
    # 8:30 AM, morning play
    dict(key="boards", clip="IMG_9364", start=0.3, beats=4, zoom=(1.32, 1.4), center=(0.42, 0.4), steady=8,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.5))),
    dict(key="kitchen", clip="IMG_9386", start=0.2, beats=4, zoom=(1.1, 1.04), center=(0.5, 0.52), steady=8, punch=0.04,
         tv=dict(zoom=(1.08, 1.04), center=(0.5, 0.5))),
    dict(key="planks", clip="IMG_9388", start=0.5, beats=2, zoom=(1.08, 1.12), center=(0.5, 0.5), steady=6, punch=0.04,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.56))),
    dict(key="tiles", clip="IMG_9366", start=0.3, beats=2, zoom=(1.2, 1.24), center=(0.5, 0.62), steady=6, punch=0.04,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.72))),
    dict(key="helper", clip="IMG_9369", start=0.6, beats=2, zoom=(1.12, 1.16), center=(0.5, 0.5), steady=6, punch=0.04,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.62))),
    dict(key="lego", clip="IMG_9367", start=0.2, beats=2, zoom=(1.06, 1.1), center=(0.5, 0.55), steady=6, punch=0.04,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.5))),
    # 9:30 AM, the infant room
    dict(key="babies", clip="IMG_9374", start=0.08, beats=6, speed=0.84, zoom=(1.0, 1.08), center=(0.45, 0.5), steady=8,
         tv=dict(zoom=(1.04, 1.1), center=(0.5, 0.47))),
    # 10:15 AM, circle time
    dict(key="circle", clip="IMG_9371", start=0.85, beats=6, speed=0.62, zoom=(1.12, 1.2), center=(0.56, 0.62), steady=8,
         tv=dict(zoom=(1.05, 1.12), center=(0.5, 0.62))),
    # 10:45 AM, music and movement
    dict(key="dance", clip="IMG_9384", start=0.3, beats=4, zoom=(1.0, 1.04), center=(0.52, 0.5), steady=8,
         tv=dict(zoom=(1.15, 1.2), center=(0.43, 0.52))),
    dict(key="dance2", clip="IMG_9380", start=0.8, beats=4, zoom=(1.3, 1.36), center=(0.5, 0.52), steady=8, punch=0.05,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.55))),
    dict(key="dance3", clip="IMG_9379", start=3.1, beats=4, zoom=(1.5, 1.6), center=(0.45, 0.5), steady=8, punch=0.05,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.5))),
    # 12:00 PM, lunch
    dict(key="cart", clip="IMG_9395", start=0.2, beats=4, zoom=(1.0, 1.04), center=(0.5, 0.5), steady=8,
         tv=dict(zoom=(1.0, 1.05), center=(0.5, 0.5))),
    dict(key="lunch", clip="IMG_9399", start=0.2, beats=4, zoom=(1.06, 1.1), center=(0.55, 0.55), steady=8, punch=0.04,
         tv=dict(zoom=(1.05, 1.1), center=(0.5, 0.62))),
    # 2:30 PM, outside
    dict(key="out", clip="IMG_9404", start=0.4, beats=4, zoom=(1.32, 1.42), center=(0.42, 0.5), steady=8,
         tv=dict(zoom=(1.05, 1.12), center=(0.5, 0.47))),
    dict(key="bike", clip="IMG_9406", start=0.75, beats=4, zoom=(1.3, 1.22), center=(0.5, 0.62), steady=8, punch=0.05,
         tv=dict(zoom=(1.1, 1.04), center=(0.5, 0.62))),
    dict(key="trike2", clip="IMG_9405", start=0.2, beats=4, zoom=(1.5, 1.58), center=(0.62, 0.52), steady=8, punch=0.05,
         tv=dict(zoom=(1.15, 1.22), center=(0.6, 0.52))),
    dict(key="end", kind="end", beats=TOTAL_BEATS - 68),
]

# the day: (film beat it starts on, the time, what's happening, one emoji)
CHAPTERS = [
    (8, "8:30 AM", "Morning play", "\U0001F9E9"),
    (24, "9:30 AM", "Bottles & books", "\U0001F37C"),
    (30, "10:15 AM", "Circle time", "\U0001F4DA"),
    (36, "10:45 AM", "Music & movement", "\U0001F3B6"),
    (48, "12:00 PM", "Lunch time", "\U0001F963"),
    (56, "2:30 PM", "Outside play", "\U0001F6B2"),
]
END_AT = 68
TITLE = ["Come spend", "a day with us"]
TITLE_SUB = "at Tiny Stars Daycare"
TAGLINE = ["Little stars today,", "bright futures tomorrow."]
CTA = "Book a tour"
PHONE = "(780) 230-1599"
ROWS = ["tinystars.ca", "10629 West Side Drive, Grande Prairie"]

LAYOUT = {
    "phone": dict(title=dict(size=124, ys=(372, 512), sub=(52, 640)), stamp=dict(y=300, s=1.0), cloud=250,
                  end=dict(logo=(300, 500), tag=(74, 770, 862), now=(34, 1000), cta=(1100, 1.0), rows=(40, 1262, 1322))),
    "feed": dict(title=dict(size=118, ys=(250, 384), sub=(50, 506)), stamp=dict(y=110, s=1.0), cloud=210,
                 end=dict(logo=(230, 250), tag=(66, 470, 552), now=(30, 668), cta=(760, 0.95), rows=(36, 902, 956))),
    "tv": dict(title=dict(size=138, ys=(330, 484), sub=(58, 628)), stamp=dict(y=100, s=1.12), cloud=200,
               end=dict(logo=(200, 150), tag=(72, 322, 410), now=(30, 508), cta=(596, 1.0), rows=(36, 716, 768))),
}[FMT]

for _sh in SHOTS:
    _sh.update(_sh.get(FMT, {}))

SWEEP = 0.56  # seconds a cloud bank takes to cross the picture


# ---------- the website's stars, clouds and type ----------
def inter(size, weight=800):
    f = ImageFont.truetype(str(FONTS / "Inter.ttf"), int(size))
    f.set_variation_by_axes([32, weight])  # optical size, weight
    return f


def star_image(size, turn=-10.0):
    """The site's star: five rounded points, flat gold deepening to amber, a thin darker rim."""
    k = 4
    s = size * k
    pts = []
    for i in range(10):
        r = (0.47 if i % 2 == 0 else 0.25) * s
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((s / 2 + r * math.cos(a), s / 2 + r * math.sin(a)))
    m = Image.new("L", (s, s), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    soft = m.filter(ImageFilter.GaussianBlur(s * 0.05))
    body = soft.point(lambda v: 255 if v > 118 else 0).filter(ImageFilter.GaussianBlur(k * 0.6))
    inner = soft.point(lambda v: 255 if v > 168 else 0).filter(ImageFilter.GaussianBlur(k * 0.6))
    ramp = np.linspace(0, 1, s, dtype=np.float32)[:, None, None]
    fill = (np.array((255, 222, 92), np.float32) * (1 - ramp) + np.array(AMBER, np.float32) * ramp).repeat(s, 1)
    out = Image.new("RGBA", (s, s), (226, 138, 6, 0))
    out.putalpha(body)
    face = Image.fromarray(fill.astype(np.uint8)).convert("RGBA")
    face.putalpha(inner)
    out = Image.alpha_composite(out, face).rotate(turn, Image.BICUBIC)
    return out.resize((size, size), Image.LANCZOS)


def cloud_row(width, height, seed, fill=WHITE, rim=RIM, line=9):
    """A bank of clouds along the bottom of a strip: puffs of different sizes, a blue line around their tops."""
    k = 2
    w, h = width * k, height * k
    rng = np.random.default_rng(seed)
    m = np.zeros((h, w), np.uint8)
    x = -rng.uniform(0, 80) * k
    while x < w + 100 * k:
        r = rng.uniform(0.3, 0.52) * h
        cy = h - rng.uniform(0.02, 0.2) * h
        cv2.circle(m, (int(x), int(cy - r * 0.35)), int(r), 255, -1, cv2.LINE_AA)
        x += r * rng.uniform(0.95, 1.45)
    cv2.rectangle(m, (0, int(h * 0.82)), (w, h), 255, -1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * line * k + 1, 2 * line * k + 1))
    edge = cv2.dilate(m, kernel)
    rgba = np.zeros((h, w, 4), np.float32)
    a_edge = edge.astype(np.float32) / 255
    a_fill = m.astype(np.float32) / 255
    rgba[..., :3] = np.array(rim, np.float32) / 255 * a_edge[..., None]
    rgba[..., 3] = a_edge
    rgba = rgba * (1 - a_fill[..., None])
    rgba[..., :3] += np.array(fill, np.float32) / 255 * a_fill[..., None]
    rgba[..., 3] += a_fill
    return cv2.resize(rgba, (width, height), interpolation=cv2.INTER_AREA)  # premultiplied


def over(img, spr, x0, y0, alpha=1.0):
    """A premultiplied sprite at a whole-pixel position, clipped to the picture (in place)."""
    h, w = spr.shape[:2]
    x0, y0 = int(round(x0)), int(round(y0))
    fx0, fy0, fx1, fy1 = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if fx1 <= fx0 or fy1 <= fy0:
        return
    s = spr[fy0 - y0:fy1 - y0, fx0 - x0:fx1 - x0]
    region = img[fy0:fy1, fx0:fx1]
    region *= 1 - s[..., 3:4] * alpha
    region += s[..., :3] * alpha


def pill_image(text, size, bg, fg, star=None, pad=(0.62, 0.34)):
    """A rounded label in Inter ExtraBold, with the site's gold star in front of the words if asked."""
    f = inter(size, 800)
    txt = lettering(text, f, 0, fill=fg, shadow=0)
    px, py = round(size * pad[0]), round(size * pad[1])
    st = star_image(round(size * 1.05)) if star else None
    gap = round(size * 0.3)
    asc, desc = f.getmetrics()
    w = txt.width + 2 * px + ((st.width + gap) if st else 0)
    h = asc + desc + 2 * py - round(size * 0.18)
    out = Image.new("RGBA", (w, h), tuple(bg) + (0,))
    out.putalpha(Image.fromarray((rounded_mask(w, h, h // 2) * 255).astype(np.uint8)))
    x = px
    if st:
        out.alpha_composite(st, (x - round(size * 0.1), (h - st.height) // 2))
        x += st.width + gap - round(size * 0.1)
    out.alpha_composite(txt, (x, (h - txt.height) // 2 + round(size * 0.02)))
    return out


def with_shadow(im, blur=14, strength=0.45, drop=8):
    pad = blur * 3
    out = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, SKY_DEEP + (0,))
    a = Image.new("L", out.size, 0)
    a.paste(im.getchannel("A"), (pad, pad + drop))
    sh.putalpha(a.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * strength)))
    out = Image.alpha_composite(out, sh)
    out.alpha_composite(im, (pad, pad))
    return out


def headline(text, size, fill=WHITE, shadow=0.75):
    """Big words that read over any picture: Inter ExtraBold, set tight, on a soft purple shadow."""
    f = inter(size, 800)
    track = -size * 0.02
    asc, desc = f.getmetrics()
    pad = 60
    w = int(sum(f.getlength(c) + track for c in text)) + 2 * pad
    mask = Image.new("L", (w, asc + desc + 2 * pad), 0)
    d = ImageDraw.Draw(mask)
    x = pad
    for c in text:
        d.text((x, pad), c, font=f, fill=255)
        x += f.getlength(c) + track
    out = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    if shadow:
        for blur, k, dy in ((22, shadow * 0.55, 10), (5, shadow * 0.5, 4)):
            layer = Image.new("RGBA", mask.size, (38, 0, 54, 0))
            layer.putalpha(mask.filter(ImageFilter.GaussianBlur(blur)).point(lambda v, k=k: int(min(255, v * k * 1.6))))
            out = Image.alpha_composite(out, layer.transform(out.size, Image.AFFINE, (1, 0, 0, 0, 1, -dy)))
    ink = Image.new("RGBA", mask.size, tuple(fill) + (0,))
    ink.putalpha(mask)
    out = Image.alpha_composite(out, ink)
    return out.crop(out.getbbox())


class Stamp:
    """The time on a white label, and under it what's happening, with one emoji."""

    def __init__(self, time, title, emoji, s):
        self.pill = to_sprite(with_shadow(pill_image(time, round(50 * s), WHITE, SKY, star=True)))
        words = headline(title, round(92 * s))
        emo = U.emoji_image(emoji, round(88 * s))
        gap = round(22 * s)
        line = Image.new("RGBA", (words.width + gap + emo.width, max(words.height, emo.height)), (0, 0, 0, 0))
        line.alpha_composite(words, (0, (line.height - words.height) // 2))
        line.alpha_composite(emo, (words.width + gap, (line.height - emo.height) // 2 - round(4 * s)))
        if line.width > W - 120:  # a long title on a narrow screen
            k = (W - 120) / line.width
            line = line.resize((int(line.width * k), int(line.height * k)), Image.LANCZOS)
        self.line = to_sprite(line)
        self.s = s

    def draw(self, img, y, since, left):
        """since: seconds since it arrived; left: seconds until the next part of the day."""
        out = clamp01(left / 0.12)
        q = since / 0.34
        if q <= 0 or out <= 0:
            return
        blit(img, self.pill, W / 2, y, 0.55 + 0.45 * ease_out_back(q, 2.2), 0, clamp01(q * 3) * out)
        q2 = (since - 0.1) / 0.5
        cy = y + round(128 * self.s)
        if out < 1:
            blit(img, self.line, W / 2, cy, 1.0, 0, out * clamp01(q2 * 3))
        else:
            rise(img, self.line, W / 2, cy, q2)


# ---------- the film ----------
def build_timeline():
    segs, b = [], 0
    for i, sh in enumerate(SHOTS):
        segs.append(dict(i=i, shot=sh, key=sh["key"], kind=sh.get("kind", "clip"), b0=b, b1=b + sh["beats"]))
        b += sh["beats"]
    for s in segs:
        s["t0"], s["t1"] = bt(s["b0"]), bt(s["b1"])
    return segs


class Film(U.Renderer):
    def __init__(self):
        self.segs = build_timeline()
        assert self.segs[-1]["b0"] == END_AT and self.segs[-1]["b1"] == TOTAL_BEATS, "the shots don't add up"
        self.total = self.segs[-1]["t1"]
        self.by_key = {s["key"]: s for s in self.segs}
        self.clips, self.cache = {}, {}
        ch = LAYOUT["cloud"]
        # a little wider than the picture, so the banks can drift sideways without showing an end
        self.cloud_front = cloud_row(W + 80, ch, 7)
        self.cloud_back = cloud_row(W + 80, ch, 21, fill=(232, 218, 250), rim=(170, 140, 222), line=0)
        self.stars = {s: to_sprite(star_image(s)) for s in (26, 40, 58, 84, 120)}
        # the sky: the website's purple, a little deeper toward the corners, with stars where the site scatters them
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt(((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H * 0.42) / (H * 0.75)) ** 2)
        k = np.clip(d - 0.25, 0, 1)[..., None]
        self.sky = (np.array(SKY, np.float32) * (1 - k * 0.55) + np.array(SKY_DEEP, np.float32) * k * 0.55) / 255
        # they keep clear of the closing card's words, and of each other
        le = LAYOUT["end"]
        x0, x1 = (W * 0.13, W * 0.87) if FMT != "tv" else (W * 0.2, W * 0.8)
        y0, y1 = le["logo"][1] - le["logo"][0] * 0.62, le["rows"][2] + 60
        self.sky_stars = []
        for i in range(400):
            x, y = (0.04 + 0.92 * hash01(i, 3)) * W, (0.03 + 0.85 * hash01(i, 5)) * H
            size = (26, 26, 40, 40, 58, 84)[int(hash01(i, 9) * 6)]
            if x0 - size < x < x1 + size and y0 - size < y < y1 + size:
                continue
            if FMT != "tv" and le["tag"][1] - 90 < y < le["tag"][2] + 90:  # the tagline runs nearly the full width
                continue
            if any(math.hypot(x - a, y - b) < (size + c) * 1.5 for a, b, c, _ in self.sky_stars):
                continue
            self.sky_stars.append((x, y, size, hash01(i, 11)))
            if len(self.sky_stars) == (30 if FMT != "tv" else 34):
                break
        self.band = self.make_band()
        tl = LAYOUT["title"]
        self.title = [to_sprite(headline(TITLE[0], tl["size"])), to_sprite(headline(TITLE[1], tl["size"], GOLD))]
        self.title_sub = to_sprite(with_shadow(pill_image(TITLE_SUB, tl["sub"][0], WHITE, SKY, star=True)))
        self.stamps = [Stamp(t, name, emo, LAYOUT["stamp"]["s"]) for _, t, name, emo in CHAPTERS]
        self.sweeps = [bt(c[0]) for c in CHAPTERS]
        le = LAYOUT["end"]
        self.logo = to_sprite(self.logo_tile(le["logo"][0]))
        self.tag = [to_sprite(headline(TAGLINE[0], le["tag"][0], WHITE, 0)),
                    to_sprite(headline(TAGLINE[1], le["tag"][0], GOLD, 0))]
        self.now = to_sprite(lettering("NOW ENROLLING", inter(le["now"][0], 700), round(le["now"][0] * 0.22),
                                       fill=(226, 200, 240), shadow=0))
        s = le["cta"][1]
        self.cta = to_sprite(with_shadow(pill_image(f"{CTA}  \u00b7  {PHONE}", round(58 * s), GOLD, SKY_DEEP,
                                                    pad=(0.8, 0.46)), 18, 0.5, 10))
        f_row = inter(le["rows"][0], 600)
        self.rows = [to_sprite(lettering(t, f_row, 0, fill=(240, 228, 248), shadow=0)) for t in ROWS]

    @staticmethod
    def logo_tile(size):
        tile = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        ImageDraw.Draw(tile).rounded_rectangle((0, 0, size * 2 - 1, size * 2 - 1), round(size * 0.44), fill=WHITE + (255,))
        tile = tile.resize((size, size), Image.LANCZOS)
        logo = logo_image(round(size * 0.8))
        tile.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
        return with_shadow(tile, 20, 0.5, 10)

    def make_band(self):
        """What crosses the picture between two parts of the day: clouds, the starry sky behind them, clouds again."""
        ch = LAYOUT["cloud"]
        body = int(H * 1.16)
        band = np.zeros((ch + body + ch, W, 4), np.float32)
        top = np.zeros((ch, W, 4), np.float32)
        lift = ch // 5
        top[:ch - lift] = self.cloud_back[lift:, 40:40 + W]
        front = self.cloud_front[:, 40:40 + W]
        top = top * (1 - front[..., 3:4]) + front
        band[:ch] = top
        pad = (body - H) // 2
        sky = np.concatenate([np.repeat(self.sky[:1], pad, 0), self.sky, np.repeat(self.sky[-1:], body - H - pad, 0)])
        band[ch:ch + body, :, :3] = sky
        band[ch:ch + body, :, 3] = 1
        band[ch + body:] = top[::-1]
        self.band_pad = ch + pad  # the band row that sits at the top of the screen when it covers the picture
        for x, y, size, _ in self.sky_stars:
            self.star_on(band, x, y + self.band_pad, size, 1.0)
        return band

    def star_on(self, img, x, y, size, scale, alpha=1.0):
        spr = self.stars[size]
        if abs(scale - 1) < 1e-3:
            h, w = spr.shape[:2]
            x0, y0 = int(round(x - w / 2)), int(round(y - h / 2))
            if x0 < 0 or y0 < 0 or x0 + w > img.shape[1] or y0 + h > img.shape[0]:
                return
            region = img[y0:y0 + h, x0:x0 + w]
            region[..., :3] = region[..., :3] * (1 - spr[..., 3:4] * alpha) + spr[..., :3] * alpha
        else:
            blit(img, spr, x, y, scale, 0, alpha)

    # ----- pictures -----
    def clip_picture(self, sg, t):
        sh = sg["shot"]
        tau = max(0.0, t - sg["t0"])
        return U.grade(self.sample(sh, tau, sg["t1"] - sg["t0"]), sh.get("sat", 1.06))

    def clouds(self, img, t, up=0.0):
        """The cloud bank along the bottom, bobbing a little (up: how far it has risen, 0..1)."""
        ch = LAYOUT["cloud"]
        y = H - ch * (0.86 * up)
        over(img, self.cloud_back, -40 + 22 * math.sin(t * 0.9), y - ch * 0.22 + 5 * math.sin(t * 1.3 + 1))
        over(img, self.cloud_front, -40 - 16 * math.sin(t * 0.7), y + 6 * math.sin(t * 1.7))

    def burst(self, img, cx, cy, since, n=9, reach=1.0, seed=0):
        """Stars thrown outward from a point, turning as they go (since: seconds)."""
        if not 0 <= since < 0.9:
            return
        q = since / 0.9
        e = ease_out_cubic(q)
        for i in range(n):
            a = (i / n + 0.07 * hash01(i, seed, 2)) * 2 * math.pi
            d = (150 + 230 * hash01(i, seed, 4)) * reach * e
            size = (26, 40, 58)[i % 3]
            k = math.sin(math.pi * min(1, q * 1.15)) ** 0.7
            blit(img, self.stars[size], cx + math.cos(a) * d, cy + math.sin(a) * d * 0.9 - 40 * e, 0.5 + 0.8 * k,
                 (q * 140 + i * 40) * (1 if i % 2 else -1), min(1, k * 1.6))

    def end_picture(self, sg, t):
        since = t - sg["t0"]
        img = self.sky.copy()
        for i, (x, y, size, ph) in enumerate(self.sky_stars):
            tw = 1 + 0.2 * math.sin(2 * math.pi * (0.5 * since + ph)) * clamp01(since / 0.4)
            self.star_on(img, x, y, size, tw)
        le = LAYOUT["end"]
        cx = W / 2
        after = t - bt(HIT)
        self.clouds(img, t, ease_out_back((since - 0.05) / 0.7, 1.2) if since > 0.05 else 0.0)
        pl = (since - 0.08) / 0.5
        if pl > 0:
            pop = 1 + 0.05 * math.exp(-after / 0.16) if after > 0 else 1.0
            blit(img, self.logo, cx, le["logo"][1], (0.6 + 0.4 * ease_out_back(pl, 2.0)) * pop, 0, clamp01(pl * 3))
        _, y1, y2 = le["tag"]
        rise(img, self.tag[0], cx, y1, (since - 0.32) / 0.5)
        rise(img, self.tag[1], cx, y2, (since - 0.46) / 0.5)
        q = (since - 0.9) / 0.4
        if q > 0:
            blit(img, self.now, cx, le["now"][1] + 12 * (1 - ease_out_cubic(q)), 1.0, 0, clamp01(q * 2))
        if after > -0.06:
            q = (after + 0.06) / 0.4
            cy = le["cta"][0]
            self.burst(img, cx, cy, after, 11, 1.15 if FMT != "tv" else 1.5, 3)
            blit(img, self.cta, cx, cy, 0.5 + 0.5 * ease_out_back(q, 2.4), 0, clamp01(q * 3))
        for i, (spr, y) in enumerate(zip(self.rows, le["rows"][1:])):
            q = (after - 0.3 - 0.14 * i) / 0.45
            if q > 0:
                blit(img, spr, cx, y + 14 * (1 - ease_out_cubic(q)), 1.0, 0, clamp01(q * 2))
        return img

    def picture(self, sg, t):
        return self.end_picture(sg, t) if sg["kind"] == "end" else self.clip_picture(sg, t)

    # ----- what goes over the picture -----
    def title_card(self, img, t):
        tl = LAYOUT["title"]
        if "title_shade" not in self.cache:
            yy = np.arange(H, dtype=np.float32)[:, None]
            mid = (tl["ys"][0] + tl["sub"][1]) / 2
            self.cache["title_shade"] = (np.exp(-((yy - mid) / (tl["size"] * 2.6)) ** 2) * 0.42)[..., None]
        img *= 1 - self.cache["title_shade"]
        self.clouds(img, t, 1.0)
        # the first line is there on frame one, settling; the gold line and the label pop in right behind it
        blit(img, self.title[0], W / 2, tl["ys"][0], 1 + 0.07 * math.exp(-t / 0.09), 0, 1.0)
        q = (t - 0.06) / 0.32
        if q > 0:
            blit(img, self.title[1], W / 2, tl["ys"][1], 0.6 + 0.4 * ease_out_back(q, 2.2), 0, clamp01(q * 3))
        q = (t - 0.3) / 0.34
        if q > 0:
            blit(img, self.title_sub, W / 2, tl["sub"][1], 0.6 + 0.4 * ease_out_back(q, 2.0), 0, clamp01(q * 3))
        self.burst(img, W / 2, tl["ys"][1], t - 0.1, 8, 1.25 if FMT != "tv" else 1.9, 1)
        # a few stars keep twinkling beside the words
        for i in range(5):
            side = -1 if i % 2 else 1
            x = W / 2 + side * (self.title[1].shape[1] / 2 + 34 + 30 * hash01(i, 31)) * (0.86 if i > 2 else 1.0)
            y = tl["ys"][0] - 70 + (tl["sub"][1] - tl["ys"][0] + 110) * hash01(i, 33)
            k = 0.5 + 0.5 * math.sin(2 * math.pi * (0.9 * t + hash01(i, 35)))
            if t > 0.5 and 20 < x < W - 20:
                blit(img, self.stars[(26, 40)[i % 2]], x, y, 0.6 + 0.5 * k, 0, clamp01((t - 0.5) * 3) * (0.35 + 0.65 * k))

    def sweep(self, img, q):
        """The cloud bank and its sky crossing the picture from the bottom to the top (q 0..1)."""
        y = H - ease_in_out(q) * (H + self.band.shape[0])
        over(img, self.band, 0, y)

    def frame(self, t):
        t = min(t, self.total - 1e-4)
        i = next(k for k, s in enumerate(self.segs) if s["t0"] <= t < s["t1"])
        sg = self.segs[i]
        nxt = self.segs[i + 1] if i + 1 < len(self.segs) else None
        keep = {sg["shot"].get("clip"), nxt["shot"].get("clip") if nxt else None}
        for name in [n for n in self.clips if n not in keep]:
            self.clips.pop(name).close()
        img = self.picture(sg, t)
        if sg["kind"] == "end":
            return img
        # the band comes in with the morning: a little flash of sun
        d = t - bt(8) - SWEEP * 0.3
        if 0 <= d < 0.3:
            img = U.flash(img, 0.3 * math.exp(-d / 0.08))
        if t < bt(8):
            self.title_card(img, t)
        for k, (b, *_rest) in enumerate(CHAPTERS):
            nb = CHAPTERS[k + 1][0] if k + 1 < len(CHAPTERS) else END_AT
            if bt(b) <= t < bt(nb):
                self.stamps[k].draw(img, LAYOUT["stamp"]["y"], t - bt(b) - 0.2, bt(nb) - SWEEP * 0.42 - t)
        for T in self.sweeps:
            q = (t - (T - SWEEP / 2)) / SWEEP
            if 0 < q < 1:
                self.sweep(img, q)
        # the last sweep stops when the sky covers the picture, and becomes the closing card
        q = (t - (bt(END_AT) - SWEEP / 2)) / SWEEP
        if 0 < q:
            self.sweep(img, min(q, 0.5))
        return img


# ---------- sound ----------
def whoosh(sr, length=0.62, seed=5):
    """Air: a soft rush that rises and falls as the clouds cross."""
    n = int(length * sr)
    t = np.arange(n, dtype=np.float32) / sr
    q = t / length
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(rng.normal(0, 1, n))
    f = np.fft.rfftfreq(n, 1 / sr)
    out = np.zeros(n, np.float32)
    for j, centre in enumerate((500, 900, 1600, 2600, 3600)):
        band = np.fft.irfft(spec * np.exp(-((np.log(f + 1) - np.log(centre)) / 0.5) ** 2), n).astype(np.float32)
        out += band * np.exp(-((q - 0.2 - j * 0.14) / 0.2) ** 2)
    out *= np.sin(np.pi * q) ** 1.4
    out /= np.abs(out).max() + 1e-9
    return np.stack([out * np.linspace(1.0, 0.7, n), out * np.linspace(0.7, 1.0, n)], 1).astype(np.float32)


def pop(sr, f0=880.0):
    """A soft round pop for a label landing."""
    n = int(0.22 * sr)
    t = np.arange(n, dtype=np.float32) / sr
    y = np.sin(2 * np.pi * (f0 * t + 140 * np.exp(-t * 30) * t)) * np.exp(-t * 26) * np.clip(t / 0.002, 0, 1)
    return np.stack([y, y], 1).astype(np.float32)


def fitted(song):
    """The song as it goes under the film: stretched, pitch kept, so `per` of its beats last one film beat."""
    src = ROOT / "source" / "music" / song["file"]
    tempo = song["beat"] * song["per"] / BEAT
    if abs(tempo - 1) < 1e-4:
        return src
    out = ROOT / "work" / f"day_song_{SONG}.wav"
    if not out.exists():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af",
                        f"rubberband=tempo={tempo:.7f}:pitchq=quality:channels=together", "-ar", "48000", "-ac", "2",
                        "-c:a", "pcm_f32le", str(out)], check=True)
    return out


def music(r, sr):
    """The song's parts laid along the film. A part starts a moment before its first beat, and the join is a short
    crossfade that is over before that beat sounds, so a jump inside the song never smears a drum hit. Each beat
    sounds 12 ms after its cut: sound that trails the picture a little reads as on time, sound that leads does not."""
    s = SONGS[SONG]
    src = fitted(s)
    sb = BEAT / s["per"]  # one song beat, in film time
    n = int(math.ceil(r.total * sr))
    out = np.zeros((n, 2), np.float32)
    lag, lead, xf = 0.012, 0.045, int(0.03 * sr)
    for k, (b_film, b_song, beats) in enumerate(s["parts"]):
        last = k == len(s["parts"]) - 1
        pre = lead if k else lag  # nothing comes before the film's first frame
        at = bt(b_film) + lag - pre
        length = r.total - at if last else beats * BEAT + pre - lead + xf / sr
        m = decode(src, max(0.0, s["first"] + b_song * sb - pre), length + 0.05)[:int(round(length * sr))]
        fin = xf if k else int(0.006 * sr)
        m[:fin] *= np.linspace(0, 1, fin)[:, None]
        if not last:
            m[-xf:] *= np.linspace(1, 0, xf)[:, None]
        i = int(round(at * sr))
        j = min(n, i + len(m))
        out[i:j] += m[:j - i]
    body = out[int(bt(8) * sr):int(bt(HIT) * sr)]
    level = float(np.sqrt((body ** 2).mean()))
    print(f"{SONG}: music level {level:.4f}", flush=True)
    if MUSIC_RMS:
        out *= MUSIC_RMS / level
    return out


def ease_peaks(raw, mix, sr):
    """Let the mix reach -14 LUFS on one steady gain. At that gain a few transient tips (a fraction of a millisecond
    each) would pass -1.5 dB, and the normaliser would then ride the level through the film instead, lifting the quiet
    opening toward the rest. A fast look-ahead limiter takes just those tips down first."""
    w = int(0.004 * sr) | 1
    spare = 1.0  # dB kept for peaks that fall between samples
    for _ in range(4):  # easing peaks takes a little loudness away, so a dense mix needs a second look
        probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(raw), "-af",
                                "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                               capture_output=True, text=True).stderr
        mm = json.loads(probe[probe.rindex("{"):probe.rindex("}") + 1])
        need = -14.0 - float(mm["input_i"])
        if float(mm["input_tp"]) + need <= -1.6:
            return
        gain = np.minimum(1.0, 10 ** ((-1.5 - need - spare) / 20) / np.maximum(np.abs(mix).max(1), 1e-9))
        gain = uniform_filter1d(minimum_filter1d(gain, w), w)  # down before the tip arrives, back up after it
        mix *= gain[:, None].astype(np.float32)
        print(f"{SONG}: eased {int((gain < 0.999).sum() / sr * 1000)} ms of peaks, the most by "
              f"{-20 * math.log10(gain.min()):.1f} dB", flush=True)
        sf.write(str(raw), mix, sr, subtype="FLOAT")
        spare += 0.4


def build_audio(r):
    sr = 48000
    s = SONGS[SONG]
    mix = music(r, sr)
    n = len(mix)

    def add(x, at, db):
        i = int(max(0, at) * sr)
        j = min(n, i + len(x))
        mix[i:j] += x[:j - i] * 10 ** (db / 20)

    title, arrive, mark_a, mark_b, hit = s["notes"]
    wh = whoosh(sr, SWEEP + 0.1)
    for k, (b, *_rest) in enumerate(CHAPTERS):
        add(wh, bt(b) - SWEEP / 2 - 0.03, -15)
        add(pop(sr, mark_b if k % 2 else mark_a), bt(b) + 0.2, -15)
        add(U.chime(sr, k, s["shift"]), bt(b) + 0.22, -21)
    add(wh, bt(END_AT) - SWEEP / 2 - 0.03, -15)
    add(pop(sr, title), 0.05, -16)
    add(U.shimmer(sr, s["shift"]), 0.1, -22)
    add(pop(sr, arrive), r.by_key["arrive"]["t0"], -18)
    add(pop(sr, hit), bt(HIT) - 0.02, -12)
    add(U.shimmer(sr, s["shift"]), bt(HIT), -15)
    tail = int(0.7 * sr)
    mix[-tail:] *= np.linspace(1, 0, tail)[:, None] ** 1.5
    raw = ROOT / "work" / f"{OUT}_mix_raw.wav"
    sf.write(str(raw), mix, sr, subtype="FLOAT")
    ease_peaks(raw, mix, sr)
    out = raw.with_name(f"{OUT}_mix.wav")
    loudness_normalise(raw, out)
    return out


def main():
    r = Film()
    print(f"{FMT}: {len(r.segs)} segments, {r.total:.2f} s", flush=True)
    if "--stills" in sys.argv:
        out = ROOT / "work" / f"day_stills_{FMT}"
        out.mkdir(parents=True, exist_ok=True)
        for arg in sys.argv[sys.argv.index("--stills") + 1:]:
            if arg.startswith("--"):
                break
            t = float(arg)
            fr = (np.clip(r.frame(t), 0, 1) * 255 + 0.5).astype(np.uint8)
            Image.fromarray(fr).save(out / f"t{t:06.2f}.jpg", quality=92)
            print("wrote", t, flush=True)
        return
    if "--audio" in sys.argv:
        print(build_audio(r))
        return
    rest = [a for a in sys.argv[1:] if a != "--all"]
    if "--remix" in sys.argv:  # the picture already rendered, with this song under it: no new render
        audio = build_audio(r)
        for size in ("", "_phone"):
            if (EXPORTS / f"{BASE}{size}.mp4").exists():
                remux(EXPORTS / f"{BASE}{size}.mp4", audio, EXPORTS / f"{OUT}{size}.mp4")
        if FMT == "phone" and "--all" in sys.argv:
            subprocess.run([sys.executable, "-I", __file__, "--tv", *rest], check=True)
        return
    EXPORTS.mkdir(exist_ok=True)
    if FMT == "phone":
        cover = (np.clip(r.frame(1.0), 0, 1) * 255 + 0.5).astype(np.uint8)
        Image.fromarray(cover).save(EXPORTS / "day_cover.jpg", quality=95)
    raw = ROOT / "work" / f"{OUT}.rgb"
    render_frames(r, raw)
    audio, dur = build_audio(r), r.total
    del r
    gc.collect()
    video = EXPORTS / f"{OUT}.mp4"
    encode(raw, video, audio, dur)
    raw.unlink()
    if FMT == "phone":
        if video.stat().st_size > 29 * 2 ** 20:
            phone_copy(video, EXPORTS / f"{OUT}_phone.mp4")
        if "--all" in sys.argv:
            subprocess.run([sys.executable, "-I", __file__, "--tv", *rest], check=True)


if __name__ == "__main__":
    main()
