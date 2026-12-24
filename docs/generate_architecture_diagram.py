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
W, H = 1520, 745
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
    "codebuild": "aws/devtools/codebuild.png",
    "eks": "aws/compute/elastic-kubernetes-service.png",
    "ecr": "aws/compute/ec2-container-registry.png",
    "dbt": "onprem/analytics/dbt.png",
    "react": "programming/framework/react.png",
}

INK = (20, 20, 20)
LINE = (25, 25, 25)
WHITE = (255, 255, 255)
PANEL = (238, 238, 238)
BRONZE = ((250, 226, 205), (222, 150, 80))
SILVER = ((220, 230, 246), (95, 125, 185))
GOLD = ((255, 242, 204), (215, 180, 60))
TABLE = ((255, 236, 179), (200, 165, 60))   # fact tables
DIM = ((255, 251, 240), (200, 165, 60))     # dimension tables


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


def agent(cx, cy, label):
    """The data agent: a chat bubble in Claude's terracotta."""
    d.rounded_rectangle(s(cx - 22, cy - 17, cx + 22, cy + 13), radius=8 * S, fill=(217, 119, 87))
    d.polygon(s(cx - 10, cy + 12, cx - 2, cy + 12, cx - 12, cy + 21), fill=(217, 119, 87))
    text(cx, cy - 2, "SQL", "bold", fill=WHITE, anchor="mm")
    text(cx, cy + 26, label)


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


def box(cx, cy, w, h, title, sub=None, colours=TABLE, font="bold"):
    fill, edge = colours
    d.rounded_rectangle(s(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2),
                        radius=4 * S, fill=fill, outline=edge, width=int(1.3 * S))
    if sub:
        text(cx, cy - 7, title, "bold", anchor="mm")
        text(cx, cy + 8, sub, "small", anchor="mm")
    else:
        text(cx, cy, title, font, anchor="mm")


# ---------------------------------------------------------------- title
text(W / 2, 12, "Actuarial Data Platform: IFRS 17 & Solvency II", "title")

# ------------------------------------------------- cross-cutting services
panel(275, 46, 1245, 106)
for i, (ic, name, desc) in enumerate([
    ("iam", "AWS IAM", "Least-privilege roles"),
    ("kms", "AWS KMS", "One CMK encrypts all"),
    ("secrets", "AWS Secrets Manager", "Anthropic API key"),
    ("sns", "Amazon SNS", "Failure and success alerts"),
    ("cloudwatch", "Amazon CloudWatch", "Logs and metrics"),
]):
    x = 300 + i * 192
    icon(ic, x + 4, 76, size=38)
    text(x + 30, 64, name, "bold", anchor="la")
    text(x + 30, 80, desc, "small", anchor="la")

# ------------------------------------------------------------- columns
TOP, BOT = 125, 610
panel(10, TOP, 225, BOT, "Data Sources")
panel(240, TOP, 375, BOT, "Bronze Layer\n(raw data)", BRONZE)
panel(390, TOP, 650, BOT, "Silver Layer\n(cleansed Parquet)", SILVER)
panel(665, TOP, 800, BOT, "Data Quality\nGate")
panel(815, TOP, 1255, BOT, "Gold Layer\n(Kimball star schema, dbt)", GOLD)
panel(1270, TOP, 1510, BOT, "Analytics /\nConsumption")

# Data sources
cylinder(55, 205, "Synthetic\npolicy, claims\n& finance")
cylinder(55, 330, "Valuation engine\n(IFRS 17, SII)\n+ market data")
icon("codebuild", 170, 265, "AWS CodeBuild\n(data seed)", size=44)
arrow(75, 205, 112, 205, 112, 258, 146, 258)
arrow(75, 330, 112, 330, 112, 272, 146, 272)
cylinder(55, 445, "Policy admin\nsystem")
icon("lambda", 170, 445, "AWS Lambda\n(hourly feed)")
arrow(75, 445, 144, 445)
icon("eventbridge", 117, 540, "Amazon EventBridge\n(6-hour schedule)", size=40)

# Bronze
icon("s3", 307, 330, "Amazon S3\n(Bronze)")
icon("crawler", 307, 515, "AWS Glue\nCrawler")
arrow(194, 265, 215, 265, 215, 318, 281, 318, label="CSV / JSON", at=(248, 307))
arrow(196, 445, 215, 445, 215, 342, 281, 342, label="JSONL", at=(248, 354))
arrow(307, 385, 307, 489, label="bronze.raw_*", at=(342, 440))

# Silver
icon("lambda", 455, 235, "AWS Lambda\n(valuation JSON)")
parquet(595, 232, "Parquet")
icon("glue", 455, 375, "AWS Glue Spark\n(extracts + feed,\ndedup, typing)")
parquet(595, 372, "Parquet")
icon("s3", 510, 525, "Amazon S3\n(Silver)")
icon("catalog", 605, 525, "AWS Glue\nData Catalog")
arrow(333, 318, 382, 318, 382, 235, 429, 235)
text(407, 213, "JSON", "small", anchor="mm")
arrow(333, 342, 382, 342, 382, 375, 429, 375)
text(406, 389, "CSV +\nJSONL", "small", anchor="mm")
arrow(481, 235, 567, 235, label="15 tables", at=(524, 224))
arrow(481, 375, 567, 375, label="partitioned", at=(524, 364))
arrow(595, 410, 595, 465, 510, 465, 510, 499, label="write", at=(553, 455))
arrow(536, 525, 579, 525, label="register", at=(557, 512))

# Data quality gate
icon("lambda", 732, 235, "AWS Lambda\n(DQ + actuarial\ncontrols)")
icon("sns", 732, 515, "Amazon SNS\nfailure alert")
arrow(621, 235, 706, 235)
arrow(621, 375, 655, 375, 655, 235, head=False)
arrow(732, 305, 732, 489)
text(732, 405, "If checks fail:\nGold is not\nrefreshed", "small", anchor="mm", bg=PANEL)

# Gold
icon("dbt", 870, 215, size=40)
icon("codebuild", 870, 300, "AWS CodeBuild\n(dbt build\n+ tests)")
arrow(758, 235, 790, 235, 790, 300, 844, 300)
facts = ["fct_profit_before_tax", "fct_ifrs17_csm_rollforward", "fct_ifrs17_insurance_svc_result",
         "fct_actual_vs_expected", "fct_solvency_position", "fct_solvency_ratio_drivers",
         "fct_own_funds_movement", "fct_scr_breakdown", "fct_premium_transactions",
         "fct_claim_payments"]
dims = ["dim_date", "dim_quarter", "dim_entity", "dim_product", "dim_group_of_contracts",
        "dim_policy", "dim_claim", "dim_scr_module", "dim_solvency_driver"]
FX, DX = 1010, 1183            # fact and dimension column centres
fy = [192 + i * 24 for i in range(len(facts))]
dy = [192 + i * 24 for i in range(len(dims))]
text(FX, 170, "Facts (measures)", "bold", anchor="mm")
text(DX, 170, "Dimensions", "bold", anchor="mm")
for t, y in zip(facts, fy):
    box(FX, y, 166, 20, t, font="small")
for t, y in zip(dims, dy):
    box(DX, y, 132, 20, t, colours=DIM, font="small")
# CodeBuild builds the facts
arrow(896, 300, 912, 300, head=False)
arrow(912, fy[0], 912, fy[-1], head=False)
for y in (fy[0], fy[len(fy) // 2], fy[-1]):
    arrow(912, y, 925, y)
# facts join their dimensions on surrogate keys (two-way arrow between the columns)
arrow(1095, 300, 1115, 300)
arrow(1115, 300, 1095, 300)
text(DX, 418, "facts join dimensions\non surrogate keys (*_key)", "small", anchor="ma")
icon("s3", 975, 525, "Amazon S3\n(Gold)")
icon("catalog", 1080, 525, "AWS Glue\nData Catalog")
arrow(975, fy[-1] + 12, 975, 499, label="Parquet", at=(1007, 468))
arrow(1001, 525, 1054, 525, label="register", at=(1027, 512))

# Analytics (queries the star schema through Athena)
icon("athena", 1320, 296, "Amazon\nAthena")
arrow(1249, dy[0], 1262, dy[0], 1262, dy[-1], 1249, dy[-1], head=False)
arrow(1262, 296, 1294, 296)
arrow(1346, 296, 1382, 296, head=False)
arrow(1382, 205, 1382, 505, head=False)
icon("quicksight", 1450, 205, "Amazon\nQuickSight", size=44)
icon("eks", 1434, 340, size=40)
icon("react", 1472, 340, size=30)
text(1450, 364, "Amazon EKS\n(React dashboard)")
agent(1450, 480, "Data agent\n(Claude)")
arrow(1382, 205, 1425, 205)
arrow(1382, 340, 1411, 340)
arrow(1382, 480, 1425, 480)

# --------------------------------------------- Step Functions orchestration
d.rounded_rectangle(s(240, 630, 1510, 715), radius=6 * S, fill=(225, 225, 225))
dashed(240, 630, 1510, 715, (110, 110, 110))
icon("sfn", 165, 665, "AWS Step Functions", size=44)
arrow(117, 596, 117, 665, 141, 665)
steps = [
    ("Policy admin", "feed", ((220, 238, 210), (110, 160, 90))),
    ("Wait", None, (WHITE, (110, 110, 110))),
    ("Bronze \u2192 Silver", "Lambda \u2016 Glue \u2016 crawler", ((226, 232, 242), (110, 110, 140))),
    ("Data quality", "gate", ((251, 228, 207), BRONZE[1])),
    ("dbt Gold", "build + tests", ((255, 236, 179), GOLD[1])),
    ("SNS success", "notification", ((250, 220, 210), (190, 100, 80))),
]
xs = [330 + i * 220 for i in range(len(steps))]
for x, (t, sub, col) in zip(xs, steps):
    box(x, 672, 140, 42, t, sub, col)
arrow(189, 665, 215, 665, 215, 672, 248, 672)
for a, b in zip(xs, xs[1:]):
    arrow(a + 70, 672, b - 72, 672)

img.save(OUT, optimize=True)
print(f"wrote {OUT}")
