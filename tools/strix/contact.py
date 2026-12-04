#!/usr/bin/env python3
"""Contact sheet of a benchmark run's periodic looks (shot-*.png), to see at
a glance where an unattended run went. Needs Pillow.

usage: contact.py <run folder> [every-nth] [out.png]
"""
import glob
import os
import sys

from PIL import Image, ImageDraw


def main() -> None:
    folder = sys.argv[1]
    nth = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    out = sys.argv[3] if len(sys.argv) > 3 else os.path.join(folder, "contact.png")
    shots = sorted(glob.glob(os.path.join(folder, "shot-*.png")))[::nth][:16]
    if not shots:
        print("no shots")
        return
    w, h, cols = 480, 270, 4
    rows = (len(shots) + cols - 1) // cols
    sheet = Image.new("RGB", (w * cols, h * rows))
    for i, path in enumerate(shots):
        im = Image.open(path).convert("RGB").resize((w, h))
        ImageDraw.Draw(im).text((6, h - 18), os.path.basename(path), fill=(255, 255, 0))
        sheet.paste(im, ((i % cols) * w, (i // cols) * h))
    sheet.save(out)
    print(out)


if __name__ == "__main__":
    main()
