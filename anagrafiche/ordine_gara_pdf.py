"""Compact PDF of the public running order (athletes and squadre)."""
import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle


# The prize-giving takes place after this row: it is marked and a new page starts.
POSIZIONE_PREMIAZIONI = 94

COLONNE = [
    ("#", 8), ("Pedana", 14), ("Gara", 14), ("Attrezzo", 22),
    ("Atleta / Squadra", 50), ("Società", 44), ("Categoria", 20), ("Livello", 18),
]  # (header, width in mm)

TESTO = ParagraphStyle("testo", fontName="Helvetica", fontSize=7.5, leading=9)


def _cella(valore):
    return Paragraph(escape(str(valore or "")), TESTO)


def _senza_anni(categoria):
    """The name without the years in parentheses, e.g. "Allieve 1 (2018-2017)" -> "Allieve 1"."""
    return re.sub(r"\s*\([^)]*\d{4}[^)]*\)", "", str(categoria or ""))


def _livello_breve(livello):
    """Shorten the leading "Promo", e.g. "Promo Base" -> "P. Base"."""
    return re.sub(r"(?i)^\s*promo\s+", "P. ", str(livello or ""))


def _partecipante(voce):
    p = voce["partecipante"]
    if not voce["riga"].squadra_id:
        return _cella(p)
    atleti = ", ".join(escape(str(atleta)) for atleta in p.atleti.all())
    return Paragraph(f"<b>{escape(p.nome)}</b><br/>{atleti}", TESTO)


def _tabella(righe, premiazioni=False):
    dati = [[titolo for titolo, _ in COLONNE], *righe]
    stile = [
        ("FONT", (0, 0), (-1, -1), "Helvetica", 7.5, 9),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5, 9),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.grey),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    if premiazioni:
        dati.append(["PREMIAZIONI"] + [""] * (len(COLONNE) - 1))
        stile += [
            ("SPAN", (0, -1), (-1, -1)),
            ("ALIGN", (0, -1), (-1, -1), "CENTER"),
            ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9, 11),
            ("BACKGROUND", (0, -1), (-1, -1), colors.lightgrey),
            # Never alone at the top of a page.
            ("NOSPLIT", (0, -2), (-1, -1)),
        ]
    return Table(dati, colWidths=[larghezza * mm for _, larghezza in COLONNE], repeatRows=1, style=stile)


def genera(voci):
    """The PDF, as bytes, of `voci`: dicts with `riga` (OrdineGara) and `partecipante`."""
    righe = []
    for posizione, voce in enumerate(voci, start=1):
        riga, p = voce["riga"], voce["partecipante"]
        righe.append([
            str(posizione),
            riga.orario_pedana.strftime("%H:%M:%S") if riga.orario_pedana else "",
            riga.orario,
            _cella(riga.attrezzo),
            _partecipante(voce),
            _cella(p.societa),
            _cella(_senza_anni(p.categoria)),
            _cella(_livello_breve(p.livello)),
        ])

    prima, dopo = righe[:POSIZIONE_PREMIAZIONI], righe[POSIZIONE_PREMIAZIONI:]
    contenuto = [_tabella(prima, premiazioni=len(righe) >= POSIZIONE_PREMIAZIONI)]
    if dopo:
        contenuto += [PageBreak(), _tabella(dopo)]

    def pie_pagina(canvas, documento):
        canvas.setFont("Helvetica", 7)
        canvas.drawString(10 * mm, 6 * mm, "Ordine Gara")
        canvas.drawRightString(A4[0] - 10 * mm, 6 * mm, f"Pagina {documento.page}")

    buffer = BytesIO()
    SimpleDocTemplate(
        buffer, pagesize=A4, title="Ordine Gara",
        leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm,
    ).build(contenuto, onFirstPage=pie_pagina, onLaterPages=pie_pagina)
    return buffer.getvalue()
