from pathlib import Path
import sqlite3, re, os
from reportlab.lib.pagesizes import A4
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Preformatted, Spacer
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from xml.sax.saxutils import escape

ROOT = Path(".")
OUT = Path("/sdcard/Download/DrnAI_Claude")
OUT.mkdir(parents=True, exist_ok=True)

SKIP = {
    ".git", "__pycache__", ".venv", "venv",
    "node_modules"
}

EXTENSIONS = {
    ".py", ".sql", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".md", ".txt"
}

KEYWORDS = re.compile(
    r"wallet|payment|token|credit|charge|"
    r"api.?key|image|vision|provider|"
    r"kaya|database|sqlite|usage|billing|"
    r"پرداخت|کیف|اعتبار|تصویر|توکن",
    re.I
)

files = []
for p in ROOT.rglob("*"):
    if not p.is_file() or any(x in SKIP for x in p.parts):
        continue
    if p.suffix.lower() not in EXTENSIONS:
        continue
    files.append(p)

# فایل‌های اصلی و کدهای مرتبط
selected = []
for p in files:
    if p.name == "bot.py" or p.name in {
        "requirements.txt", "README.md",
        ".env.example"
    } or KEYWORDS.search(str(p)):
        selected.append(p)

# همه فایل‌های Python هم برای پیدا کردن منطق جانبی
for p in files:
    if p.suffix == ".py" and p not in selected:
        selected.append(p)

selected = sorted(set(selected))

font = "Courier"
for f in [
    "/system/fonts/Roboto-Regular.ttf",
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans.ttf"
]:
    if Path(f).exists():
        try:
            pdfmetrics.registerFont(TTFont("CodeFont", f))
            font = "CodeFont"
            break
        except:
            pass

styles = getSampleStyleSheet()
code = ParagraphStyle(
    "Code", fontName=font, fontSize=6,
    leading=7.5
)

def redact_env(text):
    result = []
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key = line.split("=", 1)[0]
            line = key + "=<REDACTED>"
        result.append(line)
    return "\n".join(result)

sections = []

for p in selected:
    try:
        data = p.read_bytes()
        content = data.decode("utf-8")
        if p.name == ".env":
            content = redact_env(content)
        sections.append((str(p), content))
    except Exception as e:
        print("SKIPPED:", p, e)

# استخراج ساختار تمام دیتابیس‌های SQLite
for p in ROOT.rglob("*"):
    if not p.is_file() or p.suffix.lower() not in {
        ".db", ".sqlite", ".sqlite3"
    }:
        continue
    if any(x in SKIP for x in p.parts):
        continue
    try:
        con = sqlite3.connect(
            f"file:{p.resolve()}?mode=ro", uri=True
        )
        rows = con.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type='table' ORDER BY name"
        ).fetchall()
        schema = []
        for name, sql in rows:
            schema.append(f"\nTABLE: {name}\n{sql}\n")
            cols = con.execute(
                f'PRAGMA table_info("{name}")'
            ).fetchall()
            schema.append("COLUMNS:\n")
            for c in cols:
                schema.append(
                    f"{c[1]} | {c[2]} | "
                    f"NOT NULL={c[3]} | PK={c[5]}\n"
                )
        sections.append(
            (str(p) + " [DATABASE SCHEMA]", "".join(schema))
        )
        con.close()
    except Exception as e:
        print("DB ERROR:", p, e)

# خروجی چندقسمتی
LIMIT = 220000
groups, current, size = [], [], 0

for name, content in sections:
    block = f"\n\nFILE: {name}\n{'='*75}\n{content}"
    if current and size + len(block) > LIMIT:
        groups.append(current)
        current, size = [], 0
    current.append((name, block))
    size += len(block)

if current:
    groups.append(current)

for i, group in enumerate(groups, 1):
    story = [
        Paragraph(
            f"Drn AI - Technical Source Export - Part {i}",
            styles["Title"]
        ),
        Spacer(1, 15)
    ]

    for name, block in group:
        story.append(
            Paragraph(escape(name), styles["Heading2"])
        )
        story.append(Preformatted(block, code))
        story.append(Spacer(1, 12))

    path = OUT / f"DrnAI_Technical_{i:02}.pdf"
    doc = SimpleDocTemplate(
        str(path), pagesize=A4,
        rightMargin=25, leftMargin=25,
        topMargin=25, bottomMargin=25
    )
    doc.build(story)
    print("CREATED:", path)

print("\nSOURCE FILES:", len(selected))
print("TOTAL SECTIONS:", len(sections))
print("PDF PARTS:", len(groups))
print("OUTPUT:", OUT)
