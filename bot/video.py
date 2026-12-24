"""What every Reel shares: the pitch, the follow screen, making the video file and publishing it."""
import json
import multiprocessing
import os
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

from . import cards, clubs, config, instagram
from .cards import font, text_fit

SIZE = W, H = 1080, 1920
FPS = 30
LEFT, RIGHT = 60, 950  # clear of Instagram's buttons on the right
CENTRE = (LEFT + RIGHT) // 2
TOP, FOOT = 250, 1555  # clear of its header and caption
WHITE, INK = config.WHITE, config.INK


def ease(t):
    return 1 - (1 - max(0, min(1, t))) ** 3


def smooth(t):
    t = max(0, min(1, t))
    return t * t * (3 - 2 * t)


@lru_cache(maxsize=None)
def pitch():
    image = Image.new("RGB", SIZE)
    draw = ImageDraw.Draw(image)
    for n in range(12):
        draw.rectangle((0, n * 160, W, n * 160 + 160), fill=config.PITCH[n % 2])
    draw.line((0, H // 2, W, H // 2), fill=config.LINES, width=5)
    draw.ellipse((W // 2 - 300, H // 2 - 300, W // 2 + 300, H // 2 + 300), outline=config.LINES, width=5)
    return image


@lru_cache(maxsize=None)
def shirt(kit, size):
    return cards.picture(f"kits/{clubs.file_name(kit)}.png").resize((size, size), Image.LANCZOS)


class Video:
    """Draws any moment of a Reel. Times are in seconds. Each Reel sets end_at and length, and draws its own table."""
    ENDING = 2.4
    LAST_WORDS = ()

    def frame(self, t):
        image = pitch().copy()
        draw = ImageDraw.Draw(image)
        # The foot goes first, so that anything moving passes in front of it
        text_fit(draw, (LEFT, FOOT), config.BRAND, "Black", 34, 500, WHITE, "lm")
        text_fit(draw, (RIGHT, FOOT), self.date_label, "Medium", 34, 400, WHITE, "rm")
        if t < self.end_at:
            self.table(image, draw, t)
        else:
            self.ending(draw, t - self.end_at)
        return image

    def ending(self, draw, t):
        drop = round((1 - ease(t / 0.35)) * 120)
        for n, line in enumerate(self.LAST_WORDS):
            text_fit(draw, (LEFT, 560 + n * 150 + drop), line, "Black", 138, RIGHT - LEFT, WHITE, "lm")
        y = 1040 + drop
        cards.box(draw, (LEFT, y, RIGHT, y + 250))
        draw.text((CENTRE, y + 75), "Follow", font=font("Medium", 58), fill=INK, anchor="mm")
        text_fit(draw, (CENTRE, y + 165), config.HANDLE, "Black", 86, RIGHT - LEFT - 80, INK, "mm")

    def save(self, path):
        """Writes the video, sharing the drawing between processor cores."""
        import imageio_ffmpeg  # only needed here
        global _reel
        _reel = self
        encoder = subprocess.Popen(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
             "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest",  # a silent track
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE)
        with multiprocessing.get_context("fork").Pool(min(4, os.cpu_count() or 1)) as pool:
            for picture in pool.imap(_draw, range(round(self.length * FPS)), 4):
                encoder.stdin.write(picture)
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("the video could not be made")


def _draw(number):
    return _reel.frame(number / FPS).tobytes()


def publish(out, posts, record, video):
    """Sends a built video, once, and keeps its details as posts/<date>/<record>."""
    file = Path(out) / record
    if not file.exists():
        print("Nothing to publish")
        return
    post = json.loads(file.read_text())
    kept = Path(posts) / post["date"] / record
    if kept.exists():
        print("Already published")
        return
    account = instagram.Instagram(os.environ["INSTAGRAM_TOKEN"])
    post["media_id"] = account.publish_reel(Path(out) / video, post["caption"], post["cover"])
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(post, indent=2, ensure_ascii=False))
    print(f"Published {post['media_id']}")
