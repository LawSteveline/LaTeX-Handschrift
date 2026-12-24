"""Import editable text from PDF and Office Open XML into LaTeX fragments."""
from pathlib import Path
from zipfile import ZipFile, BadZipFile
import re
import xml.etree.ElementTree as ET

import fitz

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"


def latex_escape(text):
    replacements = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}",
                    "#": r"\#", "$": r"\$", "%": r"\%", "&": r"\&",
                    "_": r"\_", "^": r"\textasciicircum{}", "~": r"\textasciitilde{}"}
    return "".join(replacements.get(c, c) if c in "\n\t" or ord(c) >= 32 else " " for c in text)


def _tikz_color(rgb):
    if rgb is None:
        return "none"
    values = [max(0, min(255, round(float(x) * 255))) for x in rgb[:3]]
    if len(values) != 3:
        return "black"
    return "{rgb,255:red,%d;green,%d;blue,%d}" % tuple(values)


def _span_options(span, sy):
    size = max(3, min(72, float(span.get("size", 10)) * sy))
    color = int(span.get("color", 0))
    rgb = ((color >> 16 & 255)/255, (color >> 8 & 255)/255, (color & 255)/255)
    font = span.get("font", "").lower()
    style = (r"\bfseries" if "bold" in font else "") + (r"\itshape" if "italic" in font or "ital" in font else "")
    return (r"anchor=base west,inner sep=0pt,outer sep=0pt,font=\fontsize{" + f"{size:.2f}" + "}{" + f"{size*1.2:.2f}" + r"}\selectfont" + style + ",text=" + _tikz_color(rgb))


def _pdf_page_as_latex(page):
    """Rebuild positioned text and vector paths; math remains editable text."""
    sx, sy = 595.2756 / page.rect.width, 841.8898 / page.rect.height
    def point(p):
        return f"({(p.x-page.rect.x0)*sx:.2f},{(p.y-page.rect.y0)*sy:.2f})"
    lines = [r"\AddToShipoutPictureFG*{\AtPageUpperLeft{\begin{tikzpicture}[overlay,x=1pt,y=-1pt]"]
    for drawing in page.get_drawings():
        segments = []
        for item in drawing.get("items", []):
            if item[0] == "l":
                segments.append(point(item[1]) + " -- " + point(item[2]))
            elif item[0] == "c":
                segments.append(point(item[1]) + " .. controls " + point(item[2]) + " and " + point(item[3]) + " .. " + point(item[4]))
            elif item[0] == "re":
                r = item[1]
                segments.append(point(r.tl) + " rectangle " + point(r.br))
            elif item[0] == "qu":
                q = item[1]
                segments.append(point(q.ul) + " -- " + point(q.ur) + " -- " + point(q.lr) + " -- " + point(q.ll) + " -- cycle")
        if not segments:
            continue
        options = ["draw=" + _tikz_color(drawing.get("color")), "fill=" + _tikz_color(drawing.get("fill")),
                   f"line width={max(.05, float(drawing.get('width') or .1)) * (sx+sy)/2:.2f}pt"]
        if drawing.get("fill_opacity") is not None:
            options.append(f"fill opacity={drawing['fill_opacity']:.3f}")
        if drawing.get("stroke_opacity") is not None:
            options.append(f"draw opacity={drawing['stroke_opacity']:.3f}")
        lines.append(r"\path[" + ",".join(options) + "] " + " ".join(segments) + ";")
    count = 0
    for block in page.get_text("rawdict", sort=True)["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                chars = span.get("chars", [])
                while chars and chars[0].get("c", "").isspace(): chars = chars[1:]
                while chars and chars[-1].get("c", "").isspace(): chars = chars[:-1]
                if not chars: continue
                text = "".join(char.get("c", "") for char in chars)
                x, y = chars[0]["origin"]
                width = max(.1, (chars[-1]["bbox"][2] - chars[0]["bbox"][0]) * sx)
                opts = _span_options(span, sy)
                lines.append(r"\node[" + opts + f"] at ({(x-page.rect.x0)*sx:.2f},{(y-page.rect.y0)*sy:.2f}) {{" + rf"\FBSpan{{{width:.2f}}}{{" + latex_escape(text) + "}};")
                count += 1
    lines.append(r"\end{tikzpicture}}}")
    return "\n".join(lines), count


def upgrade_positioned_pdf_source(source, original_pdf):
    """Update only unchanged nodes of the original importer; keep user edits."""
    if "FORMELBLATT_POSITIONIERTER_PDF_IMPORT_V1" not in source:
        return source, 0
    replacements = {}
    with fitz.open(stream=original_pdf, filetype="pdf") as document:
        for page in document:
            sx, sy = 595.2756 / page.rect.width, 841.8898 / page.rect.height
            def spans(kind):
                for block in page.get_text(kind, sort=True)["blocks"]:
                    if block.get("type") == 0:
                        for line in block.get("lines", []):
                            yield from line.get("spans", [])
            old_spans = [s for s in spans("dict") if s.get("text", "").strip()]
            raw_spans = [s for s in spans("rawdict") if "".join(c.get("c", "") for c in s.get("chars", [])).strip()]
            if [s.get("text", "") for s in old_spans] != ["".join(c.get("c", "") for c in s.get("chars", [])) for s in raw_spans]:
                continue
            new_page, _ = _pdf_page_as_latex(page)
            new_nodes = iter(line for line in new_page.splitlines() if line.startswith(r"\node["))
            for span in old_spans:
                text = span["text"]
                new = next(new_nodes, None)
                if new is None: return source, 0
                x, y = span["origin"]
                old = (r"\node[" + _span_options(span, sy) + f"] at ({(x-page.rect.x0)*sx:.2f},{(y-page.rect.y0)*sy:.2f}) {{" + latex_escape(text) + "};")
                replacements[old] = new
    changed = 0
    lines = []
    for line in source.splitlines(keepends=True):
        plain = line.rstrip("\r\n")
        if plain in replacements:
            changed += 1
            line = replacements[plain] + line[len(plain):]
        lines.append(line)
    return "".join(lines), changed


def import_pdf(path):
    pages, warnings = [], []
    with fitz.open(path) as document:
        if document.needs_pass:
            raise ValueError("Die PDF ist passwortgeschützt. Bitte zuerst eine entsperrte Kopie speichern.")
        empty = []
        image_pages = []
        for number, page in enumerate(document, 1):
            page_latex, text_count = _pdf_page_as_latex(page)
            if page.get_images(): image_pages.append(number)
            if not text_count:
                empty.append(number)
            pages.append(page_latex + "\n" + r"\null")
    if not pages:
        raise ValueError("Die PDF enthält keine Seiten.")
    warnings.append("Text und Vektorlinien werden an ihren erkannten Positionen als TikZ gesetzt. Formeln sind dabei noch keine rekonstruierten LaTeX-Formeln; Zeichen, Schriftbild und Abstände bitte prüfen.")
    if empty:
        warnings.append("Kein Text auf Seite(n) " + ", ".join(map(str, empty)) + ". Für Scans und Handschrift ist keine Texterkennung eingebaut.")
    if image_pages:
        warnings.append("Eingebettete Rasterbilder werden nicht übernommen (betroffene Seite(n): " + ", ".join(map(str, image_pages)) + "). Vektorlinien werden soweit möglich übernommen.")
    warnings.append("Die Handschriftansicht verwendet Schriftproben an festen Positionen; Abstände, Formeln und fehlende Zeichen bitte mit dem Original vergleichen.")
    source = ("% FORMELBLATT_POSITIONIERTER_PDF_IMPORT_V1\n\\documentclass[a4paper]{article}\n\\usepackage[margin=0pt]{geometry}\n"
              "\\pagestyle{empty}\n\\begin{document}\n" + "\n\\clearpage\n".join(pages) + "\n\\end{document}\n")
    return source, warnings


def import_docx(path):
    try:
        with ZipFile(path) as package:
            xml = package.read("word/document.xml")
    except (BadZipFile, KeyError) as exc:
        raise ValueError("Die Datei ist kein gültiges DOCX-Dokument.") from exc
    root = ET.fromstring(xml)
    body = root.find(W + "body")
    if body is None:
        raise ValueError("Das Word-Dokument enthält keinen Dokumenttext.")
    warnings, output = [], []
    math_count = sum(1 for item in body.iter() if item.tag == M + "oMath")
    image_count = sum(1 for item in body.iter() if item.tag in (W + "drawing", W + "pict"))

    def text_for(element):
        parts = []
        def visit(node):
            if node.tag == M + "oMath":
                raw = "".join(x.text or "" for x in node.iter(M + "t"))
                parts.append(" [Word-Formel prüfen: " + raw + "] ")
                return
            if node.tag in (W + "t", W + "delText"):
                if node.tag == W + "t": parts.append(node.text or "")
                return
            if node.tag == W + "tab": parts.append(" "); return
            if node.tag in (W + "br", W + "cr"): parts.append("\n"); return
            for child in node: visit(child)
        visit(element)
        return "".join(parts)

    for element in body:
        if element.tag == W + "p":
            text = text_for(element).strip()
            if not text: continue
            style = element.find("./" + W + "pPr/" + W + "pStyle")
            style_name = style.get(W + "val", "") if style is not None else ""
            escaped = latex_escape(text).replace("\n", r"\par" + "\n")
            if re.match(r"(?:heading|überschrift|titel|title)", style_name, re.I):
                escaped = r"\textbf{" + escaped + "}"
            output.append(escaped + r"\par")
        elif element.tag == W + "tbl":
            for row in element.findall(W + "tr"):
                cells = [text_for(cell).strip().replace("\n", " ") for cell in row.findall(W + "tc")]
                output.append(latex_escape(" | ".join(cells)) + r"\par")
    if not output:
        output.append(r"\textit{[Kein importierbarer Text gefunden.]}\par")
    warnings.append("Word-Absätze und Tabelleninhalte werden als Text übernommen; das ursprüngliche Seitenlayout wird nicht nachgebildet.")
    if math_count:
        warnings.append(f"{math_count} Word-Formel(n) wurden nur als Prüfhilfe übernommen und müssen in LaTeX neu eingegeben werden.")
    if image_count:
        warnings.append(f"{image_count} Bild(er) oder Zeichnung(en) wurden nicht übernommen.")
    return "\n\n".join(output), warnings


def import_document(path):
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf": return import_pdf(path)
    if suffix == ".docx": return import_docx(path)
    raise ValueError("Bitte eine PDF- oder DOCX-Datei auswählen. Ältere DOC-Dateien zuerst als DOCX speichern.")
