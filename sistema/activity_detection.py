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
VERDICT_HEADING = re.compile(
    r'^[ \t]*sentencia(?: (?:absolutoria|condenatoria|de primera instancia))?(?:[ \t]*\( *va a doble cara *\))?[. :]*$', re.M)
NEGATED = re.compile(
    r'\b(?:no|nunca|jamas|sin)\s+(?:(?:se|ha|hubo|fue|existe|consta|hay|la|el|una|un|realizar|realizado|'
    r'emitio|emitido|emitir|audiencia|realizo|celebro|instalo|llevo a cabo|llevado a cabo|celebrar|celebrado|dispuesto|dispuso|'
    r'dictado|dicto|presento|formulo|de|que|aun|llego|a|pudo)\s+){0,9}$')
SUSPENSION = re.compile(r'\b(?:suspend(?:er|e|ida|ido|io|ase)|suspension|reprogram(?:a|ar|ada|ado|acion|ese)|aplazamiento)\b')
HEARING_STOP = re.compile(
    r'\b(?:(?:suspend(?:er|e|io|ase)|se cancel[ao]|cancelese|deja sin efecto|reprogram(?:a|ar|ese)) '
    r'(?:(?:la|dicha|esta) )?(?:audiencia|sesion|juicio)|'
    r'(?:audiencia|sesion|juicio) (?:fue |queda |ha sido )?(?:suspendid[ao]|cancelad[ao]|reprogramad[ao])|'
    r'(?:se suspende|se cancel[ao]|se reprograma)(?=[.;]|$))\b')
HEARING = re.compile(
    r'\b(?:acta (?:de |del )?|se (?:realizo|instalo|celebro|llevo a cabo) (?:la |el )?)'
    r'(?:audiencia (?:de |del )?)?(juicio oral|control de (?:la )?acusacion)\b')
CHARGE_EVENT = re.compile(r'\b(?:formulo|presento) (?:su |el )?requerimiento (?:de acusacion|acusatorio)\b')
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


def negated(text, position):
    return bool(NEGATED.search(text[max(0, position-90):position]))


def complaint_date(context):
    dates = list(dates_in(context))
    for start, value in dates:
        if re.search(r'\b(?:presentad[ao]|interpuest[ao]|se presento|se interpuso|recibida) '
                     r'(?:(?:el |con fecha |en fecha )(?:dia )?)?$', context[:start]):
            return start, value
    if dates:
        start, value = dates[0]
        prefix = context[:start]
        if re.search(r'\b(?:hechos?|ocurrid[ao]s?|notificad[ao]|notificacion|sucesos?)\b', prefix):
            return None
        if re.search(r'\b(?:del?|fecha)\s*:? *$', prefix) or (
            RECORD_NUMBER.match(prefix) and prefix.rstrip().endswith('(')
        ):
            return start, value
    return None


def disposition_dates(context):
    """Keep dates of the decision separate from service and receipt dates."""
    for start, value in dates_in(context):
        if not re.search(r'\b(?:notificad[ao]|notificacion|se notifico|recibid[ao]|recepcion|comunicad[ao])'
                         r'(?: (?:el|dia|de|del|con|fecha|en))*[ :]*$', context[:start]):
            yield start, value


def event_date(text, match):
    """Use dates explicitly attached to a dated act, before or after its verb."""
    after = text[match.end():match.end()+110]
    for start, value in dates_in(after):
        if re.fullmatch(r'[\s,:-]*(?:fiscal )?(?:(?:realizada|celebrada|presentado) )?(?:de fecha |con fecha |fecha: ?|del |el )?', after[:start]):
            return value
        break
    before = text[max(0, match.start()-150):match.start()]
    for start, end, value in reversed(list(date_spans(before))):
        if re.search(r'\b(?:con fecha|el|en fecha) $', before[:start]) and re.fullmatch(
            r'[, ]*(?:(?:el )?ministerio publico |(?:la )?fiscalia )?', before[end:]
        ):
            return value
    return None


def find_activities(pages):
    recognized = {}
    numbered_on_page = set()
    repeated_complaints = set()

    def add(code, stage, label, event_date, page, position, prefix='', *, direct=False):
        if negated(text, position):
            return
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
        elif code == 'denuncia':
            # Keep separate narratives on the same day, collapse exact repeated citations.
            citation = re.split(r'(?<=[.!?;])\s+', text[position:position+370], maxsplit=1)[0]
            before = re.split(r'[.!?;]\s+', text[max(0, position-150):position])[-1].strip()
            if not re.search(r'\b(?:presento|interpuso|formulo|efectuo|realizo|denunciante|radico)\b', before):
                before = ''
            after = text[position+len(citation):position+len(citation)+150]
            complainant = re.match(r'\s*(?:denunciante|presentad[ao] por)\s*:?\s*[^.;!?]+', after)
            signature = (event_date, before, citation, complainant[0] if complainant else '')
            if signature in repeated_complaints:
                return
            repeated_complaints.add(signature)
            identity = 'complaint:' + '|'.join(re.sub(r'\d{1,2}[/.-]\d{1,2}[/.-]\d{4}', '{fecha}', part)
                                                for part in signature[1:])
        recognized.setdefault((code, event_date, identity), dict(
            code=code, stage=stage, title=label, date=event_date, page=page, identity=identity,
            excerpt=original[max(0, position-155):position+370].replace('\x00', ''),
            confidence='Alta' if direct else 'Media',
        ))

    prior_verdict = False
    for page_number, page in enumerate(pages, 1):
        original = ' '.join(page.split())
        text = normalized_text(original)

        for match in COMPLAINT.finditer(text):
            context = re.split(r';|\b(?:nota de agente|oficio|acta de|informe|escrito de denuncia|denuncia verbal|denuncia penal)\b',
                               text[match.end():match.end()+250], maxsplit=1)[0]
            found = complaint_date(context)
            filed = re.search(r'\b(?:presento|interpuso|formulo) (?:una |la )?$', text[max(0, match.start()-45):match.start()])
            if filed and not found:
                dated = next(date_spans(context), None)
                if dated and re.fullmatch(r'\s*el (?:dia )?', context[:dated[0]]):
                    found = dated[0], dated[2]
            if found:
                prefix = context[:found[0]]
                add('denuncia', 'preliminar', 'Denuncia citada en el PDF', found[1], page_number,
                    match.start(), prefix, direct=bool(filed or re.search(r'presentad|interpuest', prefix)))

        dispositions = list(DISPOSITION.finditer(text))
        for index, match in enumerate(dispositions):
            stop = dispositions[index+1].start() if index+1 < len(dispositions) else len(text)
            context = text[match.end():min(stop, match.end()+300)]
            actions = sorted((m.start(), m.end(), code, title)
                             for pattern, code, title in (
                                 (FORMALIZATION, 'formalizacion', 'Formalización de la investigación preparatoria'),
                                 (CONCLUSION, 'conclusion', 'Conclusión de la investigación preparatoria'))
                             for m in pattern.finditer(context))
            previous = 0
            for action_index, (start, end, code, title) in enumerate(actions):
                dates = list(disposition_dates(context[previous:start]))
                prefix = context[:dates[-1][0]] if dates and previous == 0 else ''
                when = dates[-1][1] if dates else None
                next_start = actions[action_index+1][0] if action_index+1 < len(actions) else len(context)
                following = context[end:min(end+100, next_start)]
                explicit = next(date_spans(following), None)
                consumed = end
                if explicit and re.fullmatch(r'[, ]*(?:el|del|de fecha|con fecha) ', following[:explicit[0]]):
                    when = explicit[2]
                    consumed = end + explicit[1]
                if when and not negated(context, start):
                    add(code, 'preparatoria', title, when, page_number, match.start() if not previous else match.end()+start,
                        prefix, direct=bool(consumed > end or len(dates) == 1))
                previous = consumed

        for match in HEARING.finditer(text):
            when = event_date(text, match)
            following = text[match.end():match.end()+150]
            stop = HEARING_STOP.search(following)
            if when and (not stop or negated(following, stop.start())):
                trial = match[1] == 'juicio oral'
                add('juicio_oral' if trial else 'control', 'juicio' if trial else 'intermedia',
                    'Audiencia de juicio oral' if trial else 'Audiencia de control de acusación',
                    when, page_number, match.start(), direct=True)

        for match in CHARGE_EVENT.finditer(text):
            if when := event_date(text, match):
                add('acusacion', 'intermedia', 'Requerimiento de acusación fiscal', when,
                    page_number, match.start(), direct=True)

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

        headers = list(RESOLUTION_HEADER.finditer(text))
        # Align standalone headings with offsets in the flattened text.
        verdicts = set()
        pending = prior_verdict
        offset = 0
        for line in normalized_text(page).splitlines():
            line = ' '.join(line.split())
            if not line:
                continue
            if VERDICT_HEADING.fullmatch(line):
                pending = True
            elif pending and (resolution := RESOLUTION_HEADER.search(line)):
                verdicts.add(offset + resolution.start())
                pending = False
            offset += len(line) + 1
        for index, header in enumerate(headers):
            stop = headers[index+1].start() if index+1 < len(headers) else len(text)
            context = text[header.end():min(stop, header.end()+950)]
            found = next(dates_in(context[:220].split('vistos y oidos')[0]), None)
            if not found:
                continue
            if header.start() in verdicts and not HEARING_STOP.search(context[:200]):
                add('sentencia', 'juicio', 'Sentencia de juicio oral', found[1], page_number,
                    header.start(), context[:found[0]])
            elif re.search(r'\bdado cuenta\b', context[:300]) and re.search(
                r'\bcorrase traslado\b.{0,420}\bacusad[ao]|\bcorrase traslado\b.{0,420}\bacusacion\b', context,
            ):
                add('traslado', 'intermedia', 'Resolución de traslado de la acusación', found[1], page_number,
                    header.start(), context[:found[0]])
            elif re.search(r'\b(?:se resuelve|resuelvo|se dispone|se suspende|se reprograma)\b', context):
                title = 'Resolución judicial'
                if SUSPENSION.search(context) and 'audiencia' in context:
                    title = 'Suspensión o reprogramación de audiencia'
                stage_match = re.search(r'\b(juicio oral|control de (?:la )?acusacion)\b', context)
                if stage_match and not negated(context, stage_match.start()):
                    stage = 'juicio' if stage_match[1] == 'juicio oral' else 'intermedia'
                    add('resolucion', stage, title, found[1], page_number, header.start(), context[:found[0]])
        prior_verdict = pending and bool(VERDICT_HEADING.search(normalized_text(page)))

    return sorted(recognized.values(), key=lambda item: (item['date'], item['page']))
