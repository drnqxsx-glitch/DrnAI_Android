from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Preformatted,
    PageBreak, Spacer
)
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from xml.sax.saxutils import escape
import textwrap

ROOT = Path(".")
OUT = Path("/sdcard/Download/DrnAI_PDF")
OUT.mkdir(parents=True, exist_ok=True)

# تلاش برای استفاده از فونت یونیکد
font = "Courier"
for candidate in [
    "/system/fonts/NotoSans-Regular.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans.ttf"
]:
    if Path(candidate).exists():
        try:
            pdfmetrics.registerFont(TTFont("UnicodeFont", candidate))
            font = "UnicodeFont"
            break
        except:
            pass

files = sorted(p for p in ROOT.rglob("*") if p.is_file())

styles = getSampleStyleSheet()
title_style = ParagraphStyle(
    "FileTitle", parent=styles["Heading2"],
    fontName="Helvetica", fontSize=9, leading=12
)
code_style = ParagraphStyle(
    "Code", fontName=font, fontSize=6,
    leading=7.5, leftIndent=3
)

groups = []
current = []
current_size = 0
LIMIT = 350_000

for path in files:
    try:
        raw = path.read_bytes()
        try:
            content = raw.decode("utf-8")
            encoding = "UTF-8"
        except UnicodeDecodeError:
            content = raw.hex()
            encoding = "HEX (Binary file)"

        header = (
            f"FILE: {path}\n"
            f"SIZE: {len(raw)} bytes\n"
            f"FORMAT: {encoding}\n"
            + "=" * 70 + "\n"
        )

        content = "\n".join(
            textwrap.wrap(
                line, width=105,
                replace_whitespace=False,
                drop_whitespace=False
            ) or [""]
            for line in content.splitlines()
        )

        text = header + content + "\n\n"
        chunks = [
            text[i:i+7000]
            for i in range(0, len(text), 7000)
        ]

        for i, chunk in enumerate(chunks):
            size = len(chunk.encode("utf-8"))

            if current and current_size + size > LIMIT:
                groups.append(current)
                current = []
                current_size = 0

            current.append((str(path), i + 1, len(chunks), chunk))
            current_size += size

    except Exception as e:
        print("ERROR:", path, e)

if current:
    groups.append(current)

for index, group in enumerate(groups, 1):
    destination = OUT / f"DrnAI_Part_{index:03}.pdf"

    doc = SimpleDocTemplate(
        str(destination),
        pagesize=A4,
        rightMargin=28,
        leftMargin=28,
        topMargin=30,
        bottomMargin=30
    )

    story = [
        Paragraph(
            f"Drn AI - Complete Project Export - Part {index}",
            styles["Title"]
        ),
        Spacer(1, 15)
    ]

    for name, part, total, chunk in group:
        story.append(
            Paragraph(
                escape(f"{name} | Section {part}/{total}"),
                title_style
            )
        )
        story.append(Preformatted(chunk, code_style))
        story.append(Spacer(1, 10))

    doc.build(story)
    print("CREATED:", destination)

print("\nTOTAL FILES:", len(files))
print("TOTAL PDF PARTS:", len(groups))
print("OUTPUT:", OUT)
