"""Génère rapport_partie_C.pdf et rapport_partie_C.docx à partir de rapport_partie_C.md.

PDF : Markdown -> HTML -> PDF avec Microsoft Edge (ou Chrome) sans fenêtre.
Word : conversion simple avec python-docx (titres, paragraphes, listes, tableaux,
code, images), pour pouvoir retoucher le rapport dans Word.

    py docs/generer_rapport.py

Les chemins des images sont relatifs au dossier docs/ (comme dans un éditeur Markdown).
Une image manquante est remplacée par un encadré « À ajouter » qui indique le fichier attendu.
"""
import html
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

DOCS = Path(__file__).resolve().parent
SOURCE = DOCS / "rapport_partie_C.md"
PDF = DOCS / "rapport_partie_C.pdf"
DOCX = DOCS / "rapport_partie_C.docx"
NAVIGATEURS = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
               Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
               Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")]

CSS = """
@page { size: A4; margin: 16mm 15mm; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10.3pt; line-height: 1.45; color: #222; }
h1 { font-size: 19pt; color: #3d2a7a; border-bottom: 3px solid #3d2a7a; padding-bottom: 4px; margin-top: 0; }
h2 { font-size: 14.5pt; color: #3d2a7a; border-bottom: 1px solid #d7cdee; margin-top: 24px;
     page-break-after: avoid; }
h3 { font-size: 11.5pt; color: #5b3fb4; page-break-after: avoid; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 14px; font-size: 9pt;
        page-break-inside: avoid; }
th, td { border: 1px solid #c7bfdc; padding: 3px 6px; vertical-align: top; text-align: left; }
th { background: #efeaf9; }
code { font-family: Consolas, monospace; font-size: 8.6pt; background: #f4f2f8; padding: 0 3px; }
pre { background: #f4f2f8; border: 1px solid #e0dbea; padding: 7px; font-size: 7.7pt;
      white-space: pre-wrap; page-break-inside: avoid; }
pre code { background: none; padding: 0; font-size: inherit; }
blockquote { border-left: 4px solid #5b3fb4; margin: 8px 0; padding: 4px 12px; background: #f6f3fc; }
figure { margin: 12px 0; text-align: center; page-break-inside: avoid; }
figure img { max-width: 100%; max-height: 105mm; border: 1px solid #ddd; }
figure.grande img { max-height: 170mm; }
figure.telephone img { max-height: 120mm; }
figcaption { font-size: 8.8pt; color: #555; font-style: italic; margin-top: 4px; }
.manquante { border: 2px dashed #c77700; background: #fff8ec; color: #8a5300; padding: 16px;
             margin: 12px 0; text-align: center; page-break-inside: avoid; font-size: 9.5pt; }
hr { border: none; border-top: 1px solid #ccd; margin: 16px 0; }
"""


def classe_image(chemin: str) -> str:
    if "mobile" in chemin:
        return "telephone"
    if "mosaique" in chemin or "dashboard_orange" in chemin:
        return "grande"
    return ""


def remplacer_images(texte):
    """Transforme chaque image Markdown en <figure>, ou en encadré si le fichier manque."""
    def remplacer(m):
        legende, chemin = m.group(1), m.group(2)
        fichier = (DOCS / chemin).resolve()
        if fichier.exists():
            return (f'<figure class="{classe_image(chemin)}"><img src="{fichier.as_uri()}" '
                    f'alt="{html.escape(legende)}"><figcaption>{html.escape(legende)}</figcaption></figure>')
        return (f'<div class="manquante">📷 <b>À ajouter</b> : {html.escape(legende)}'
                f'<br><code>{html.escape(chemin)}</code></div>')
    return re.sub(r"^!\[(.*?)\]\((.*?)\)\s*$", remplacer, texte, flags=re.MULTILINE)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    texte = remplacer_images(SOURCE.read_text(encoding="utf-8"))
    corps = markdown.markdown(texte, extensions=["tables", "fenced_code", "sane_lists"])
    page = (f'<!doctype html><html lang="fr"><head><meta charset="utf-8">'
            f'<title>Rapport partie C : salle d\'étude intelligente</title><style>{CSS}</style></head>'
            f'<body>{corps}</body></html>')

    navigateur = next((n for n in NAVIGATEURS if n.exists()), None)
    if navigateur is None:
        raise SystemExit("Ni Edge ni Chrome trouvé : ouvrez rapport_partie_C.md dans un éditeur "
                         "Markdown et exportez-le en PDF à la main.")

    with tempfile.TemporaryDirectory() as dossier:
        fichier_html = Path(dossier) / "rapport.html"
        fichier_html.write_text(page, encoding="utf-8")
        subprocess.run([str(navigateur), "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        "--allow-file-access-from-files", f"--user-data-dir={Path(dossier) / 'profil'}",
                        f"--print-to-pdf={PDF}", fichier_html.as_uri()],
                       check=True, capture_output=True, timeout=180)
    manquantes = len(re.findall(r'class="manquante"', corps))
    print(f"PDF écrit : {PDF}  ({manquantes} image(s) manquante(s))")
    generer_docx()
    print(f"Word écrit : {DOCX}")


# ---------------------------------------------------------------------------
# Version Word
# ---------------------------------------------------------------------------
def ajouter_texte(paragraphe, texte):
    """Ajoute du texte avec **gras**, *italique*, `code` et [liens](...) à un paragraphe Word."""
    from docx.shared import Pt
    texte = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", texte)        # lien -> son texte
    texte = texte.replace(r"\*", "\u2217")                          # astérisque échappé
    for morceau in re.split(r"(\*\*.+?\*\*|`[^`]+`|\*[^*]+\*)", texte):
        if not morceau:
            continue
        if morceau.startswith("**"):
            paragraphe.add_run(morceau[2:-2]).bold = True
        elif morceau.startswith("`"):
            run = paragraphe.add_run(morceau[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        elif morceau.startswith("*") and len(morceau) > 1:
            paragraphe.add_run(morceau[1:-1]).italic = True
        else:
            paragraphe.add_run(morceau.replace("\u2217", "*"))


def largeur_image(chemin: str):
    from docx.shared import Cm
    if "mobile" in chemin:
        return Cm(5.5)
    if "figures" in chemin:
        return Cm(15.5)
    return Cm(16.5)


def generer_docx():
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    doc = Document()
    for section in doc.sections:
        section.left_margin = section.right_margin = Cm(2)
        section.top_margin = section.bottom_margin = Cm(1.8)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)

    lignes = SOURCE.read_text(encoding="utf-8").splitlines()
    i, paragraphe = 0, []

    def vider():
        if paragraphe:
            ajouter_texte(doc.add_paragraph(), " ".join(paragraphe))
            paragraphe.clear()

    while i < len(lignes):
        ligne = lignes[i]
        brut = ligne.strip()
        if brut.startswith("```"):                      # bloc de code
            vider()
            i += 1
            code = []
            while i < len(lignes) and not lignes[i].strip().startswith("```"):
                code.append(lignes[i])
                i += 1
            p = doc.add_paragraph()
            run = p.add_run("\n".join(code))
            run.font.name = "Consolas"
            run.font.size = Pt(8)
        elif m := re.match(r"^(#{1,3}) (.*)", brut):      # titre
            vider()
            doc.add_heading(m.group(2), level=len(m.group(1)) - 1 if len(m.group(1)) > 1 else 0)
        elif m := re.match(r"^!\[(.*?)\]\((.*?)\)$", brut):  # image
            vider()
            fichier = (DOCS / m.group(2)).resolve()
            if fichier.exists():
                doc.add_picture(str(fichier), width=largeur_image(m.group(2)))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            legende = doc.add_paragraph()
            legende.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = legende.add_run(m.group(1) if fichier.exists() else f"[À ajouter : {m.group(2)}] {m.group(1)}")
            run.italic = True
            run.font.size = Pt(9)
        elif brut.startswith("|"):                       # tableau
            vider()
            rangees = []
            while i < len(lignes) and lignes[i].strip().startswith("|"):
                cellules = [c.strip() for c in lignes[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{3,}:?", c) for c in cellules):
                    rangees.append(cellules)
                i += 1
            i -= 1
            table = doc.add_table(rows=len(rangees), cols=max(len(r) for r in rangees))
            table.style = "Table Grid"
            for r, rangee in enumerate(rangees):
                for c, texte in enumerate(rangee):
                    cellule = table.cell(r, c)
                    ajouter_texte(cellule.paragraphs[0], texte)
                    for run in cellule.paragraphs[0].runs:
                        run.font.size = Pt(9)
                        if r == 0:
                            run.bold = True
            doc.add_paragraph()
        elif m := re.match(r"^(- |\d+\. )(.*)", brut):    # liste
            vider()
            style = "List Bullet" if m.group(1) == "- " else "List Number"
            texte = m.group(2)
            # les lignes suivantes indentées font partie du même élément de liste
            while (i + 1 < len(lignes) and lignes[i + 1].startswith("  ") and lignes[i + 1].strip()
                   and not re.match(r"^(- |\d+\. )", lignes[i + 1].strip())):
                i += 1
                texte += " " + lignes[i].strip()
            ajouter_texte(doc.add_paragraph(style=style), texte)
        elif brut.startswith(">"):                       # citation
            vider()
            p = doc.add_paragraph()
            ajouter_texte(p, brut.lstrip("> "))
            p.paragraph_format.left_indent = Cm(1)
        elif brut == "---":
            vider()
        elif not brut:
            vider()
        else:
            paragraphe.append(brut)
        i += 1
    vider()
    doc.save(DOCX)


if __name__ == "__main__":
    main()
