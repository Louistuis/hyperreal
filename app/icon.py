"""Draws the app icon: a warm lens with a burst of light, on a dark rounded square."""
import math
import sys

from PIL import Image, ImageDraw, ImageFilter

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

# Dark rounded tile with a soft vertical gradient.
tile = Image.new("RGBA", (S, S), (0, 0, 0, 0))
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = y / S
    gd.line([(0, y), (S, y)], fill=(int(30 - 16 * t), int(28 - 15 * t), int(34 - 16 * t), 255))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((100, 100, S - 100, S - 100), radius=185, fill=255)
tile.paste(grad, (0, 0), mask)
img.alpha_composite(tile)

# Rays.
rays = Image.new("RGBA", (S, S), (0, 0, 0, 0))
rd = ImageDraw.Draw(rays)
c = S / 2
for i in range(24):
    a = i * math.tau / 24
    r0, r1 = 250, (360 if i % 2 else 318)
    w = 13 if i % 2 else 9
    rd.line([(c + r0 * math.cos(a), c + r0 * math.sin(a)), (c + r1 * math.cos(a), c + r1 * math.sin(a))],
            fill=(255, 190, 96, 235 if i % 2 else 150), width=w)
img.alpha_composite(rays.filter(ImageFilter.GaussianBlur(1.2)))

# Glow, then the lens.
glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(glow).ellipse((c - 250, c - 250, c + 250, c + 250), fill=(255, 160, 60, 120))
img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(60)))
lens = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ld = ImageDraw.Draw(lens)
for r in range(200, 0, -1):
    t = r / 200
    ld.ellipse((c - r, c - r, c + r, c + r),
               fill=(255, int(236 - 96 * t), int(190 - 150 * t), 255))
ld.ellipse((c - 200, c - 200, c + 200, c + 200), outline=(255, 232, 190, 255), width=6)
img.alpha_composite(lens)
hi = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(hi).ellipse((c - 120, c - 140, c - 20, c - 60), fill=(255, 255, 255, 110))
img.alpha_composite(hi.filter(ImageFilter.GaussianBlur(22)))

img.save(sys.argv[1])
