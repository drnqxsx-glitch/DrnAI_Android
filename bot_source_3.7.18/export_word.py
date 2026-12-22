from pathlib import Path
import zipfile, html, hashlib, sqlite3, os

ROOT = Path.home() / "telegram_ai_bot_v250"
OUT = Path("/sdcard/Download/DrnAI_COMPLETE_PROJECT.docx")

SKIP = {
    ".git", "__pycache__", ".venv", "venv",
    "node_modules"
}

def xml(s):
    return html.escape(str(s), quote=False)

files = sorted(
    p for p in ROOT.rglob("*")
    if p.is_file() and not any(x in SKIP for x in p.parts)
)

body = []

def paragraph(text, style=None):
    s = xml(text)
    st = f'<w:pStyle w:val="{style}"/>' if style else ""
    body.append(
        f'<w:p><w:pPr>{st}</w:pPr>'
        f'<w:r><w:t xml:space="preserve">{s}</w:t></w:r></w:p>'
    )

paragraph("Drn AI - Complete Project Export", "Title")
paragraph(f"Total files: {len(files)}")

for p in files:
    rel = str(p.relative_to(ROOT))
    paragraph("=" * 60)
    paragraph("FILE: " + rel, "Heading1")

    try:
        data = p.read_bytes()
        paragraph(f"SIZE: {len(data)} bytes")
        paragraph("SHA256: " + hashlib.sha256(data).hexdigest())

        if p.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
            con = sqlite3.connect(
                f"file:{p.resolve()}?mode=ro", uri=True
            )
            tables = con.execute(
                "SELECT name, sql FROM sqlite_master "
                "WHERE type='table'"
            ).fetchall()

            for name, sql in tables:
                paragraph("TABLE: " + name)
                paragraph(sql or "")
                for c in con.execute(
                    f'PRAGMA table_info("{name}")'
                ).fetchall():
                    paragraph(
                        f"{c[1]} | {c[2]} | PK={c[5]}"
                    )
            con.close()
            continue

        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            content = "[BINARY HEX]\n" + data.hex()

        for line in content.splitlines():
            paragraph(line)

    except Exception as e:
        paragraph("ERROR: " + str(e))

    paragraph("")

document = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body>
{"".join(body)}
<w:sectPr/>
</w:body>
</w:document>'''

styles = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>
</w:styles>'''

content_types = '''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>'''

rels = '''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>'''

docrels = '''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>'''

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", content_types)
    z.writestr("_rels/.rels", rels)
    z.writestr("word/document.xml", document)
    z.writestr("word/styles.xml", styles)
    z.writestr("word/_rels/document.xml.rels", docrels)

print("SUCCESS")
print("FILES:", len(files))
print("OUTPUT:", OUT)
print("SIZE:", OUT.stat().st_size)
