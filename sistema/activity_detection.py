"""Identify dated procedural records in the text of a PDF."""

from datetime import date
import re
from unicodedata import normalize, combining


UNITS = ('cero', 'uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve')
NUMBERS = {word: value for value, word in enumerate(UNITS)}
NUMBERS.update({word: value for value, word in enumerate((
    'diez', 'once', 'doce', 'trece', 'catorce', 'quince', 'dieciseis', 'diecisiete', 'dieciocho', 'diecinueve',
    'veinte', 'veintiuno', 'veintidos', 'veintitres', 'veinticuatro', 'veinticinco', 'veintiseis',
    'veintisiete', 'veintiocho', 'veintinueve',
), 10)})
for tens, term in enumerate(('treinta', 'cuarenta', 'cincuenta', 'sesenta', 'setenta', 'ochenta', 'noventa'), 3):
    NUMBERS[term] = tens * 10
    NUMBERS.update({f'{term} y {unit}': tens * 10 + value for value, unit in enumerate(UNITS[1:], 1)})

MONTHS = {name: value for value, name in enumerate((
    'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
), 1)}
MONTHS['setiembre'] = 9
DAY_WORDS = '|'.join(word for word, value in NUMBERS.items() if 1 <= value <= 31)
YEAR_WORDS = '|'.join(sorted(NUMBERS, key=len, reverse=True))
WRITTEN_DATE = re.compile(
    rf'\b(?P<day>\d{{1,2}}|{DAY_WORDS}) de (?P<month>{"|".join(MONTHS)}) '
    rf'del? (?:ano )?(?P<year>(?:19|20)\d{{2}}|dos mil(?: (?:{YEAR_WORDS}))?|mil novecientos(?: (?:{YEAR_WORDS}))?)\b',
)
NUMERIC_DATE = re.compile(r'(?<![\d/-])(\d{1,2})([/.-])(\d{1,2})\2((?:19|20)\d{2})(?![\d/-])')
COMPLAINT = re.compile(r'\b(?:acta de denuncia(?: verbal)?|denuncia verbal|escrito de denuncia|denuncia penal)\b')
DISPOSITION = re.compile(r'\bdisposicion fiscal\b')
FORMALIZATION = re.compile(r'\bformaliz(?:acion|o|a) (?:y continuacion )?(?:de )?(?:la )?investigacion preparatoria\b')
CONCLUSION = re.compile(r'\b(?:conclusion|concluyo|cierre) (?:de )?(?:la )?investigacion preparatoria\b')
RESOLUTION_HEADER = re.compile(r'\bresolucion\s+(?:numero|nro\.?|n[.°º]+)\s*:?')
HEARING_CONTEXT = re.compile(r'\bv[ií]stos y o[ií]dos\b.{0,650}\bjuicio\b')
DATED_TRIAL_ORDER = re.compile(r'\bauto de enjuiciamiento\s+(?:de fecha|del)\s+')
RECORD_NUMBER = re.compile(r'^\s*:?\s*(?:numero|nro\.?|n[.°º]+)?\s*:?\s*(\d+(?:[-/]\d+)*)\b')


def normalized_text(text):
    return ''.join(character for character in normalize('NFD', text.lower()) if not combining(character))


def date_spans(text):
    dates = []
    for match in WRITTEN_DATE.finditer(text):
        day, month, year = match.group('day', 'month', 'year')
        day = int(day) if day.isdecimal() else NUMBERS[day]
        if year.isdecimal():
            year = int(year)
        else:
            base = 'dos mil' if year.startswith('dos mil') else 'mil novecientos'
            year = (2000 if base == 'dos mil' else 1900) + NUMBERS.get(year[len(base):].strip(), 0)
        dates.append((match.start(), match.end(), day, MONTHS[month], year))
    for match in NUMERIC_DATE.finditer(text):
        day, month, year = map(int, (match[1], match[3], match[4]))
        dates.append((match.start(), match.end(), day, month, year))
    for position, end, day, month, year in sorted(dates):
        try:
            yield position, end, date(year, month, day).isoformat()
        except ValueError:
            continue


def dates_in(text):
    for start, _, value in date_spans(text):
        yield start, value


def find_activities(pages):
    recognized = {}
    numbered_on_page = set()

    def add(code, stage, label, event_date, page, position, prefix=''):
        number = RECORD_NUMBER.match(prefix)
        identity = f'p{page}-{position}'
        if number:
            # A record from 2018 may also be cited as 02-2018, 2/2018 or just 2.
            parts = [part.lstrip('0') or '0' for part in re.split('[-/]', number[1])]
            if len(parts) == 2 and parts[1] == event_date[:4]:
                parts.pop()
            identity = 'n' + '-'.join(parts)
            numbered_on_page.add((code, event_date, page))
            label += f' N.º {number[1][:60]}'
        elif (code, event_date, page) in numbered_on_page and prefix.strip() in ('del', 'de fecha'):
            # A bare reference after the numbered record on this page repeats its date.
            return
        recognized.setdefault((code, event_date, identity), dict(
            code=code, stage=stage, title=label, date=event_date, page=page, identity=identity,
        ))

    for page_number, page in enumerate(pages, 1):
        text = ' '.join(normalized_text(page).split())

        for match in COMPLAINT.finditer(text):
            context = re.split(r';|\b(?:nota de agente|oficio|acta de|informe|escrito de denuncia)\b',
                               text[match.end():match.end()+155], maxsplit=1)[0]
            found = next(dates_in(context), None)
            if found:
                prefix = context[:found[0]]
                if re.search(r'\b(?:del?|presentad[ao](?: el)?|fecha)\b', prefix) or (
                    RECORD_NUMBER.match(prefix) and prefix.rstrip().endswith('(')
                ):
                    add('denuncia', 'preliminar', 'Denuncia citada en el PDF', found[1], page_number,
                        match.start(), prefix)

        dispositions = list(DISPOSITION.finditer(text))
        for index, match in enumerate(dispositions):
            stop = dispositions[index+1].start() if index+1 < len(dispositions) else len(text)
            context = text[match.end():min(stop, match.end()+300)]
            found = next(dates_in(context[:155]), None)
            if found and FORMALIZATION.search(context):
                add('formalizacion', 'preparatoria', 'Formalización de la investigación preparatoria', found[1],
                    page_number, match.start(), context[:found[0]])
            if found and CONCLUSION.search(context):
                add('conclusion', 'preparatoria', 'Conclusión de la investigación preparatoria', found[1],
                    page_number, match.start(), context[:found[0]])

        for match in re.finditer(r'\basunto\s*:\s*remite requerimiento (?:acusatorio|de acusacion)\b', text):
            header = text[max(0, match.start()-450):match.start()]
            dates = list(dates_in(header))
            if dates and re.search(r'\boficio\b', header):
                add('remision', 'intermedia', 'Remisión del requerimiento de acusación', dates[-1][1],
                    page_number, match.start(), header.rsplit('oficio', 1)[-1])

        for match in DATED_TRIAL_ORDER.finditer(text):
            found = next(dates_in(text[match.end():match.end()+70]), None)
            if found and found[0] < 15:
                add('enjuiciamiento', 'intermedia', 'Auto de enjuiciamiento citado en el PDF', found[1],
                    page_number, match.start())

        for header in RESOLUTION_HEADER.finditer(text[:2100]):
            context = text[header.end():header.end()+950]
            found = next(dates_in(context[:220]), None)
            if found and HEARING_CONTEXT.search(context):
                add('sentencia', 'juicio', 'Sentencia de juicio oral', found[1], page_number,
                    header.start(), context[:found[0]])
            if found and re.search(r'\bdado cuenta\b', context[:300]) and re.search(
                r'\bcorrase traslado\b.{0,420}\bacusad[ao]|\bcorrase traslado\b.{0,420}\bacusacion\b', context,
            ):
                add('traslado', 'intermedia', 'Resolución de traslado de la acusación', found[1], page_number,
                    header.start(), context[:found[0]])

    return sorted(recognized.values(), key=lambda item: (item['date'], item['page']))
