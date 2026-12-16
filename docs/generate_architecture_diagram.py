#!/usr/bin/env python3
"""Render docs/architecture.png, the architecture diagram shown in the README.

The layout is fixed by hand so the picture reads left to right like the
pipeline itself. The AWS service icons come from the `diagrams` package.

    pip install diagrams pillow
    python3 docs/generate_architecture_diagram.py
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 3  # render scale: all coordinates below are in 1x units
W, H = 1300, 715
OUT = Path(__file__).resolve().parent / "architecture.png"

spec = importlib.util.find_spec("diagrams")
if spec is None or spec.origin is None:
    raise SystemExit("Install the icon set first: pip install diagrams pillow")
ICONS = Path(spec.origin).parent.parent / "resources"

ICON = {
    "lambda": "aws/compute/lambda.png",
    "glue": "aws/analytics/glue.png",
    "crawler": "aws/analytics/glue-crawlers.png",
    "catalog": "aws/analytics/glue-data-catalog.png",
    "athena": "aws/analytics/athena.png",
    "quicksight": "aws/analytics/quicksight.png",
    "s3": "aws/storage/simple-storage-service-s3-bucket.png",
    "sfn": "aws/integration/step-functions.png",
    "sns": "aws/integration/simple-notification-service-sns.png",
    "eventbridge": "aws/integration/eventbridge.png",
    "iam": "aws/security/identity-and-access-management-iam.png",
    "kms": "aws/security/key-management-service.png",
    "secrets": "aws/security/secrets-manager.png",
    "cloudwatch": "aws/management/cloudwatch.png",
}

INK = (20, 20, 20)
LINE = (25, 25, 25)
WHITE = (255, 255, 255)
PANEL = (238, 238, 238)
BRONZE = ((250, 226, 205), (222, 150, 80))
SILVER = ((220, 230, 246), (95, 125, 185))
GOLD = ((255, 242, 204), (215, 180, 60))
TABLE = ((255, 236, 179), (200, 165, 60))


def _font(bold: bool, size: float) -> ImageFont.FreeTypeFont:
    names = (["Arial Bold.ttf", "Helvetica-Bold.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["Arial.ttf", "Helvetica.ttf", "DejaVuSans.ttf"])
    for d in ("/System/Library/Fonts/Supplemental", "/Library/Fonts",
              "/usr/share/fonts/truetype/dejavu", "C:/Windows/Fonts"):
        for n in names:
            if (Path(d) / n).exists():
                return ImageFont.truetype(str(Path(d) / n), int(size * S))
    return ImageFont.load_default(int(size * S))


F = {
    "title": _font(True, 22),
    "head": _font(True, 13.5),
    "bold": _font(True, 11.5),
    "text": _font(False, 11.5),
    "small": _font(False, 10.5),
}

img = Image.new("RGB", (W * S, H * S), WHITE)
d = ImageDraw.Draw(img)


def s(*v: float) -> list[float]:
    return [x * S for x in v]


def text(x, y, msg, font="text", fill=INK, anchor="ma", bg=None):
    f = F[font]
    if bg:
        b = d.multiline_textbbox((x * S, y * S), msg, font=f, anchor=anchor,
                                 align="center", spacing=1 * S)
        d.rectangle([b[0] - 2 * S, b[1] - 1 * S, b[2] + 2 * S, b[3] + 1 * S], fill=bg)
    d.multiline_text((x * S, y * S), msg, font=f, fill=fill, anchor=anchor,
                     align="center", spacing=1 * S)


def dashed(x0, y0, x1, y1, colour, dash=6, gap=4):
    for ax, ay, bx, by in ((x0, y0, x1, y0), (x1, y0, x1, y1),
                           (x1, y1, x0, y1), (x0, y1, x0, y0)):
        n = abs(bx - ax) + abs(by - ay)
        ux, uy = (bx - ax) / n, (by - ay) / n
        p = 0.0
        while p < n:
            q = min(p + dash, n)
            d.line(s(ax + ux * p, ay + uy * p, ax + ux * q, ay + uy * q),
                   fill=colour, width=int(1.3 * S))
            p = q + gap


def panel(x0, y0, x1, y1, title=None, colours=None):
    fill = colours[0] if colours else PANEL
    d.rounded_rectangle(s(x0, y0, x1, y1), radius=6 * S, fill=fill)
    if colours:
        dashed(x0, y0, x1, y1, colours[1])
    if title:
        text((x0 + x1) / 2, y0 + 8, title, "head")


def icon(name, cx, cy, label=None, size=48):
    im = Image.open(ICONS / ICON[name]).convert("RGBA")
    im = im.resize((int(size * S), int(size * S)), Image.LANCZOS)
    img.paste(im, (int((cx - size / 2) * S), int((cy - size / 2) * S)), im)
    if label:
        text(cx, cy + size / 2 + 4, label, bg=None)


def youtube(cx, cy, label):
    d.rounded_rectangle(s(cx - 23, cy - 16, cx + 23, cy + 16), radius=9 * S,
                        fill=(255, 0, 0))
    d.polygon(s(cx - 7, cy - 9, cx - 7, cy + 9, cx + 10, cy), fill=WHITE)
    text(cx, cy + 22, label)


def cylinder(cx, cy, label):
    w, h, e = 36, 42, 10
    x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
    d.rectangle(s(x0, y0 + e / 2, x1, y1 - e / 2), fill=WHITE)
    for x in (x0, x1):
        d.line(s(x, y0 + e / 2, x, y1 - e / 2), fill=LINE, width=int(1.6 * S))
    d.chord(s(x0, y1 - e, x1, y1), 0, 180, fill=WHITE, outline=LINE, width=int(1.6 * S))
    for k in (1, 2):
        yy = y0 + k * (h - e) / 3
        d.arc(s(x0, yy, x1, yy + e), 0, 180, fill=LINE, width=int(1.6 * S))
    d.ellipse(s(x0, y0, x1, y0 + e), fill=WHITE, outline=LINE, width=int(1.6 * S))
    text(cx, cy + h / 2 + 4, label)


def terminal(cx, cy, label):
    d.rounded_rectangle(s(cx - 22, cy - 18, cx + 22, cy + 18), radius=5 * S,
                        fill=(45, 50, 60))
    text(cx - 14, cy - 8, "$_", "bold", fill=(120, 230, 120), anchor="la")
    text(cx, cy + 24, label)


def parquet(cx, cy, label):
    """Blue striped tile in the style of the Apache Parquet logo."""
    blue, light = (60, 110, 200), (140, 175, 235)
    for k in range(5):
        off = k * 5.5 - 11
        col = blue if k % 2 == 0 else light
        d.polygon(s(cx - 18 + off, cy + 8, cx - 2 + off, cy - 12,
                    cx + 3 + off, cy - 12, cx - 13 + off, cy + 8),
                  fill=col)
    d.polygon(s(cx - 22, cy + 8, cx + 20, cy + 8, cx + 16, cy + 13, cx - 26, cy + 13),
              fill=blue)
    text(cx, cy + 20, label)


def arrow(*pts, label=None, at=None, colour=LINE, head=True, font="small"):
    xy = list(zip(pts[0::2], pts[1::2]))
    d.line([(x * S, y * S) for x, y in xy], fill=colour, width=int(1.3 * S), joint="curve")
    if head:
        (ax, ay), (bx, by) = xy[-2], xy[-1]
        n = max(abs(bx - ax), abs(by - ay)) or 1
        ux, uy = (bx - ax) / n, (by - ay) / n
        px, py = -uy, ux
        d.polygon(s(bx, by, bx - ux * 8 + px * 4, by - uy * 8 + py * 4,
                    bx - ux * 8 - px * 4, by - uy * 8 - py * 4), fill=colour)
    if label and at:
        text(at[0], at[1], label, font, anchor="mm", fill=colour)


def box(cx, cy, w, h, title, sub=None, colours=TABLE):
    fill, edge = colours
    d.rounded_rectangle(s(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2),
                        radius=4 * S, fill=fill, outline=edge, width=int(1.3 * S))
    if sub:
        text(cx, cy - 7, title, "bold", anchor="mm")
        text(cx, cy + 8, sub, "small", anchor="mm")
    else:
        text(cx, cy, title, "bold", anchor="mm")


# ---------------------------------------------------------------- title
text(W / 2, 12, "YouTube Trending Data Pipeline", "title")

# ------------------------------------------------- cross-cutting services
panel(190, 46, 1110, 106)
for i, (ic, name, desc) in enumerate([
    ("iam", "AWS IAM", "Roles and permissions"),
    ("kms", "AWS KMS", "Encryption keys"),
    ("secrets", "AWS Secrets Manager", "YouTube API key"),
    ("sns", "Amazon SNS", "Failure and success alerts"),
    ("cloudwatch", "Amazon CloudWatch", "Logging and monitoring"),
]):
    x = 215 + i * 182
    icon(ic, x + 4, 76, size=38)
    text(x + 30, 64, name, "bold", anchor="la")
    text(x + 30, 80, desc, "small", anchor="la")

# ------------------------------------------------------------- columns
TOP, BOT = 125, 600
panel(10, TOP, 215, BOT, "Data Sources")
panel(230, TOP, 375, BOT, "Bronze Layer\n(raw data)", BRONZE)
panel(390, TOP, 640, BOT, "Silver Layer\n(cleansed)", SILVER)
panel(655, TOP, 800, BOT, "Data Quality\nGate")
panel(815, TOP, 1120, BOT, "Gold Layer\n(business aggregations)", GOLD)
panel(1135, TOP, 1290, BOT, "Analytics /\nConsumption")

# Data sources
youtube(52, 235, "YouTube\nData API")
icon("lambda", 160, 235, "AWS Lambda\n(Ingestion)")
cylinder(52, 375, "Kaggle\nDataset")
terminal(160, 375, "Upload\nScript")
icon("eventbridge", 112, 500, "Amazon EventBridge\n(6-hour schedule)")
arrow(77, 235, 134, 235)
arrow(72, 375, 136, 375)

# Bronze
icon("s3", 302, 320, "Amazon S3\n(Bronze)")
icon("crawler", 302, 505, "AWS Glue\nCrawler")
arrow(186, 235, 205, 235, 205, 310, 276, 310)
arrow(184, 375, 205, 375, 205, 332, 276, 332)
arrow(302, 375, 302, 479)

# Silver
icon("lambda", 455, 235, "AWS Lambda\n(Transformation)")
parquet(590, 232, "Parquet")
icon("glue", 455, 360, "AWS Glue\n(Cleansing\nETL)")
parquet(590, 357, "Parquet")
icon("s3", 505, 505, "Amazon S3\n(Silver)")
icon("catalog", 595, 505, "AWS Glue\nData Catalog")
arrow(328, 310, 382, 310, 382, 235, 429, 235)
text(405, 213, "raw\nJSON", "small", anchor="mm")
arrow(328, 332, 382, 332, 382, 360, 429, 360)
text(408, 380, "CSV/\nJSON", "small", anchor="mm")
arrow(481, 235, 562, 235, label="transforms", at=(522, 224))
arrow(481, 360, 562, 360, label="transforms", at=(522, 349))
arrow(590, 395, 590, 440, 505, 440, 505, 479, label="write", at=(548, 430))
arrow(531, 505, 569, 505, label="register", at=(551, 492))

# Data quality gate
icon("lambda", 727, 235, "AWS Lambda\n(Validation)")
icon("sns", 727, 505, "Amazon SNS\nfailure alert")
arrow(616, 235, 701, 235)
arrow(616, 360, 648, 360, 648, 235, head=False)
arrow(727, 300, 727, 479)
text(727, 395, "If checks fail\nfailure alert", "small", anchor="mm", bg=PANEL)

# Gold
icon("glue", 848, 360, "AWS Glue\n(Aggregation\nETL)")
arrow(753, 235, 808, 235, 808, 360, 822, 360)
tables = ["trending_analytics", "channel_analytics", "category_analytics"]
ty = [230, 300, 370]
for t, y in zip(tables, ty):
    box(985, y, 150, 34, t)
arrow(874, 360, 892, 360, head=False)
arrow(892, 230, 892, 370, head=False)
for y in ty:
    arrow(892, y, 908, y)
icon("s3", 950, 510, "Amazon S3\n(Gold)")
icon("catalog", 1060, 510, "AWS Glue\nData Catalog")
arrow(950, 387, 950, 484, label="aggregations", at=(995, 435))
arrow(976, 510, 1034, 510, label="Parquet", at=(1005, 497))

# Analytics
icon("athena", 1212, 255, "Amazon\nAthena")
icon("quicksight", 1212, 425, "Amazon\nQuickSight")
for y in ty:
    arrow(1060, y, 1100, y, head=False)
arrow(1100, 230, 1100, 370, head=False)
arrow(1100, 300, 1150, 300, head=False)
arrow(1150, 255, 1150, 425, head=False)
arrow(1150, 255, 1186, 255, label="queries", at=(1168, 244))
arrow(1150, 425, 1186, 425, label="queries", at=(1168, 414))

# --------------------------------------------- Step Functions orchestration
d.rounded_rectangle(s(230, 620, 1120, 690), radius=6 * S, fill=(225, 225, 225))
dashed(230, 620, 1120, 690, (110, 110, 110))
icon("sfn", 160, 648, "AWS Step Functions", size=44)
arrow(112, 562, 112, 648, 136, 648)
steps = [
    ("Ingestion", None, ((220, 238, 210), (110, 160, 90))),
    ("Wait", None, (WHITE, (110, 110, 110))),
    ("Silver transforms", "(parallel branches)", ((226, 232, 242), (110, 110, 140))),
    ("Data Quality", "check", ((251, 228, 207), BRONZE[1])),
    ("Gold", "aggregation", ((255, 236, 179), GOLD[1])),
    ("SNS success", "notification", ((250, 220, 210), (190, 100, 80))),
]
xs = [305 + i * 148 for i in range(len(steps))]
for x, (t, sub, col) in zip(xs, steps):
    box(x, 655, 120, 40, t, sub, col)
arrow(184, 648, 210, 648, 210, 655, 243, 655)
for a, b in zip(xs, xs[1:]):
    arrow(a + 60, 655, b - 62, 655)

img.save(OUT, optimize=True)
print(f"wrote {OUT}")
