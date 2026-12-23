"""Propose case metadata from a PDF without storing it or sending it elsewhere."""

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic

from .activity_detection import find_activities, negated, normalized_text, VERDICT_HEADING
from .sheet_detection import detect_sheet


REFERENCE = re.compile(
    r'(?<!\d)(\d{4,5})\s*-\s*(\d{4})\s*-\s*(\d{1,3})\s*-\s*(\d{4})'
    r'\s*-\s*([A-Z]{2})\s*-\s*([A-Z]{2})\s*-\s*(\d{2})(?!\d)', re.I,
)
SHORT_REFERENCE = re.compile(r'(?<!\d)(\d{4,5})\s*-\s*(\d{4})\s*-\s*(\d{1,3})(?!\d)')
COURT = re.compile(r'^(?:\d+[°ºª.]?\s+)?JUZ(?:GADO|\.)\s+[A-ZÁÉÍÓÚÑ].+', re.I)
OFFENSE = re.compile(r'(?:^|[ \t]{2,})DELITOS?\s*:\s*(\S.*?)(?=[ \t]{2,}|$)', re.I)
CHARGE = re.compile(r'^REQUERIMIENTO DE ACUSACI[ÓO]N(?: FISCAL)?\s*[.:]?$', re.I)
RESOLUTION = re.compile(r'^RESOLUCI[ÓO]N\s*(?:N[ÚU]MERO|NR[Oº°]\.?|N[.°º]+)?\s*[:.]?\s*([A-ZÁÉÍÓÚÑ\d]+(?: [A-ZÁÉÍÓÚÑ\d]+){0,6})\s*[.:]?$', re.I)
ASCII_DASHES = str.maketrans({c: '-' for c in ('–', '—', '−', '‐', '‑')})
TEXT_BATCH_SIZE = 200
TEXT_LIMIT = 12_000_000
OCR_TEXT_LIMIT = 48_000
STAGE_RULES = {
    'preliminar': (
        ('Diligencias preliminares', r'\bdiligencias? preliminares?\b'),
        ('Denuncia identificada', r'\b(?:acta de denuncia|denuncia verbal|escrito de denuncia|denuncia penal)\b'),
        ('Referencia a investigación preliminar', r'\binvestigaci[óo]n preliminar\b'),
    ),
    'preparatoria': (
        ('Formalización de la investigación preparatoria', r'\bformaliz(?:aci[óo]n|[óo]|a(?:r|da)?)\s+(?:y continuaci[óo]n\s+)?(?:de\s+)?(?:la\s+)?investigaci[óo]n preparatoria\b'),
        ('Conclusión de la investigación preparatoria', r'\b(?:conclusi[óo]n|concluy[óo]|cierre)\s+(?:de\s+)?(?:la\s+)?investigaci[óo]n preparatoria\b'),
    ),
    'intermedia': (
        ('Auto de enjuiciamiento', r'\bauto de enjuiciamiento\b'),
        ('Control de acusación', r'\bcontrol de (?:la )?acusaci[óo]n\b'),
        ('Requerimiento de acusación', r'\brequerimiento (?:acusatorio|de acusaci[óo]n)\b'),
    ),
    'juicio': (
        ('Acta de juicio oral', r'\bacta (?:de |del )?(?:audiencia (?:de |del )?)?juicio oral\b'),
        ('Celebración del juicio', r'\b(?:se (?:instal[óo]|realiz[óo]|llev[óo] a cabo)|celebrad[ao])\s+(?:(?:el|la)\s+)?(?:audiencia (?:de |del )?)?juicio oral\b'),
        ('Sentencia', VERDICT_HEADING.pattern),
    ),
}


def run_local(*arguments, timeout):
    try:
        subprocess.run(arguments, check=True, timeout=timeout, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def page_ranges(numbers):
    ranges = []
    for number in numbers:
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    return ', '.join(str(first) if first == last else f'{first}–{last}' for first, last in ranges)


def pdf_text(content, page_count):
    with TemporaryDirectory(prefix='expediente-pdf-') as temporary:
        folder = Path(temporary)
        source = folder / 'original.pdf'
        extracted = folder / 'texto.txt'
        source.write_bytes(content)
        pages = []
        incomplete = set()
        remaining_text = TEXT_LIMIT
        deadline = monotonic() + 45
        for first in range(1, page_count+1, TEXT_BATCH_SIZE):
            remaining = deadline - monotonic()
            if remaining <= 0 or remaining_text <= 0:
                break
            last = min(first + TEXT_BATCH_SIZE - 1, page_count)
            if run_local('pdftotext', '-f', str(first), '-l', str(last), '-layout',
                         str(source), str(extracted), timeout=min(12, remaining)) and extracted.is_file():
                with extracted.open(encoding='utf8', errors='replace') as text:
                    raw = text.read(remaining_text + 1)
                pages.extend(raw[:remaining_text].split('\f')[:last-first+1])
                if len(raw) > remaining_text:
                    incomplete.add(len(pages))
                remaining_text -= len(raw)
            pages.extend([''] * (last-len(pages)))
        scanned = False
        needs_ocr = [index for index, text in enumerate(pages) if sum(character.isalnum() for character in text) < 80]
        incomplete.update(index + 1 for index in needs_ocr)
        deadline = monotonic() + 90
        for index in needs_ocr:
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            page = str(index + 1)
            image = folder / 'ocr.png'
            ocr = folder / 'ocr'
            rendered = run_local('pdftoppm', '-f', page, '-l', page, '-singlefile', '-scale-to', '1800',
                                 '-gray', '-png', str(source), str(image.with_suffix('')), timeout=min(5, remaining))
            remaining = deadline - monotonic()
            if rendered and remaining > 0 and run_local('tesseract', str(image), str(ocr), '-l', 'spa',
                                                        '--psm', '3', timeout=min(6, remaining)):
                with ocr.with_suffix('.txt').open(encoding='utf8', errors='replace') as text:
                    raw = text.read(OCR_TEXT_LIMIT + 1)
                    recognized = raw[:OCR_TEXT_LIMIT].strip()
                if len(raw) <= OCR_TEXT_LIMIT and any(char.isalnum() for char in recognized):
                    incomplete.discard(index + 1)
                if len(recognized) > len(pages[index].strip()):
                    pages[index] = recognized
                    scanned = True
        warnings = []
        if incomplete:
            warnings.append(f'Lectura incompleta o sin texto en las páginas {page_ranges(sorted(incomplete))}.')
        if page_count > len(pages):
            warnings.append(f'Se revisaron solo las primeras {len(pages)} de {page_count} páginas.')
        return pages, scanned, ' '.join(warnings)


def _compact(value):
    return ' '.join(value.split()).strip(' .;:')


def _display(value):
    return value.capitalize() if value.isupper() else value


def primary_reference(pages):
    first_short = fallback = ''
    for page in pages:
        for line in page.translate(ASCII_DASHES).splitlines():
            labelled = re.match(r'^\s*(?:expediente\b|exp\.)', line, re.I)
            match = REFERENCE.search(line)
            if labelled and not match:
                short = SHORT_REFERENCE.search(line)
                if short and not first_short:
                    first_short = '-'.join(short.groups())
            if match:
                number = '-'.join(match.groups()).upper()
                if first_short and references_match(first_short, number):
                    return number
                if labelled and not first_short:
                    return number
                fallback = fallback or number
    return first_short or fallback


def references_match(expected, detected):
    def parts(value):
        normalized = value.translate(ASCII_DASHES).strip().upper()
        match = REFERENCE.fullmatch(normalized) or SHORT_REFERENCE.fullmatch(normalized)
        if not match:
            return (normalized,)
        return tuple(int(part) if part.isdecimal() else part for part in match.groups())

    # A short reference identifies only the first three components.
    return all(a == b for a, b in zip(parts(expected), parts(detected)))


def suggest_case(name, content, page_count):
    pages, scanned, warning = pdf_text(content, page_count)
    report = analyze_pages(pages, warning)
    raw_lines = [line.strip() for page in pages[:8] for line in page.splitlines() if line.strip()]
    lines = [_compact(line.translate(ASCII_DASHES)) for line in raw_lines]
    lines = [line for line in lines if line]

    court = next((_display(line[:180]) for line in lines if COURT.fullmatch(line) and len(line) <= 180), '')
    offenses = []
    for line in raw_lines:
        match = OFFENSE.search(line)
        if match:
            offense = _compact(match[1])
            if 2 <= len(offense) <= 140 and offense.casefold() not in {item.casefold() for item in offenses}:
                offenses.append(_display(offense))
    resolution = next((match[1].lower() for line in lines if (match := RESOLUTION.fullmatch(line))), '')
    if any(VERDICT_HEADING.fullmatch(normalized_text(line)) for line in lines):
        kind = 'Sentencia'
    elif any(CHARGE.fullmatch(line) for line in lines):
        kind = 'Requerimiento de acusación fiscal'
    elif resolution:
        kind = 'Resolución judicial'
    else:
        kind = ''
    subject = ' y '.join(offenses[:2])
    if subject and kind:
        title = f'{subject} · {kind}'
    else:
        title = subject or kind or Path(name).stem

    summary = []
    if kind:
        summary.append(f'Documento identificado: {kind}.')
    if subject:
        summary.append(f'Materia consignada: {subject}.')
    if court:
        summary.append(f'Órgano consignado: {court}.')
    if resolution and kind in ('Sentencia', 'Resolución judicial'):
        summary.append(f'Resolución: {resolution}.')

    return {
        'reference': report.reference, 'title': title[:250], 'summary': '\n'.join(summary), 'ocr': scanned,
        'filename_title': not (subject or kind), 'stages': report.stages, 'warning': report.warning,
        'draft_count': len(report.drafts), 'sheet_count': sum(bool(value) for value in report.sheet.values()),
    }


def stage_references(pages):
    evidence = {}
    # Retain line breaks for headings, and fold them for phrases split by the PDF layout.
    normalized = ['\n'.join(' '.join(line.split()) for line in normalized_text(page).splitlines()) for page in pages]
    for stage, rules in STAGE_RULES.items():
        for label, pattern in rules:
            expression = re.compile(pattern, re.MULTILINE)
            page = next((index for index, lines in enumerate(normalized, 1)
                         if any(not negated(text, match.start()) for text in (lines, ' '.join(lines.split()))
                                for match in expression.finditer(text))), None)
            if page is not None:
                evidence[stage] = {'page': page, 'label': label}
                break
    return evidence


@dataclass
class PdfAnalysis:
    reference: str
    stages: dict
    drafts: list
    sheet: dict
    warning: str

    def validate_reference(self, expected, filename):
        if self.reference and not references_match(expected, self.reference):
            raise ValueError(
                f'«{filename}» indica el expediente {self.reference} y la ficha indica {expected}. '
                'Revisa el número y el PDF. Se canceló la operación.'
            )

    def stored_analysis(self):
        return {**self.stages, '_coverage': {'warning': self.warning, 'reference': self.reference}}


def analyze_pages(pages, warning):
    drafts = find_activities(pages)
    stages = stage_references(pages)
    for draft in drafts:
        stages.setdefault(draft['stage'], {'page': draft['page'], 'label': draft['title']})
    return PdfAnalysis(primary_reference(pages), stages, drafts, detect_sheet(pages, drafts), warning)


def analyze_pdf(content, page_count):
    pages, _, warning = pdf_text(content, page_count)
    return analyze_pages(pages, warning)
