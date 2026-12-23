"""Find case-sheet fields in judicial PDFs without assuming missing dates."""

from datetime import datetime
import re

from .activity_detection import date_spans, negated, normalized_text


COURT_NAME = re.compile(r'^(?:\d+\s*[°ºª.]?\s*)?(?:juzgado|juz\.|tribunal)\s+\S', re.I)
JUDICIAL_PANEL = re.compile(r'\ba cargo de los magistrados\s*:\s*([^;:]{18,240});', re.I)
SCHEDULING = re.compile(
    r'\b(?:senal[ea]se|se senala|se senalo|(?:re)?program[ea]se|se (?:re)?program[ao]|'
    r'fij[ea]se|se fija|se fijo|cit[ea]se|se cita)\b[^.;]{0,75}?\baudiencia\b',
)
HEARING_LABEL = re.compile(r'^\s*audiencia(?: de [^:]{1,45})?\s*:', re.M)
CANCELLATION = re.compile(
    r'\b(?:(?:dej(?:a|o|ese|ar) sin efecto|queda sin efecto|se cancel[ao]|cancelese|se suspende|suspendase)'
    r'\s+(?:(?:la|dicha|esta|esa|presente|citacion a|programacion de|fecha de)\s+){0,3}audiencia|'
    r'audiencia (?:(?:del |de fecha |programada para el )[^;]{1,65}? )?'
    r'(?:fue |queda |ha sido )?(?:suspendida|cancelada|dejada sin efecto))\b')
HOUR = re.compile(
    r'\s*[,–-]?\s*(?:(?:a\s+(?:la|las|horas)|hora(?:s)?\s*:?|a)\s*)?'
    r'\b([01]?\d|2[0-3])(?:[:.](\d{2})(?![:.]?\d)|(?=\s*[ap]\.?\s*m\b))'
    r'(?:\s*([ap])\.?\s*m\b\.?)?(?!\w)'
)
END_OF_NOTICE = re.compile(r';|\.(?=\s+[a-z])|\b(?:sello|recepcion|notificacion|otra audiencia|audiencia realizada)\b')
PLATFORMS = {
    'Virtual (Google Meet)': r'\b(?:google (?:hangouts )?meet|meet\.google\.com)\b',
    'Virtual (Microsoft Teams)': r'\bmicrosoft teams\b',
    'Virtual (Zoom)': r'\b(?:zoom|zoom\.us)\b',
}


def clean_field(value):
    return ' '.join(value.split()).strip(' :;–-')


def ordered_values(values):
    return list(dict.fromkeys(value for value in values if value))


def header_fields(pages):
    courts, labelled_courts, judges, panels = [], [], [], []
    for page in pages[:8]:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        if not any(re.search(r'\bexpediente\b', line, re.I) for line in lines[:35]):
            continue
        for line in lines[:35]:
            columns = re.split(r'\s{2,}', line)
            if len(columns) == 1 and COURT_NAME.match(line) and 13 <= len(line) <= 200:
                courts.append(clean_field(line))
            for index, column in enumerate(columns):
                match = re.fullmatch(r'(JUECES|JUEZA|JUEZ|JUZGADO|TRIBUNAL)(?:\s*:\s*(.*))?', column, re.I)
                if match is None:
                    continue
                value = match[2] or (columns[index+1] if index+1 < len(columns) else '')
                value = clean_field(value)
                label = match[1].lower()
                if label in ('juzgado', 'tribunal'):
                    if 10 <= len(value) <= 200:
                        labelled_courts.append(value)
                elif 6 <= len(value) <= 150 and len(value.split()) >= 2 and not any(char.isdigit() for char in value):
                    judges.append(value.title() if value.isupper() else value)
        match = JUDICIAL_PANEL.search(' '.join(lines))
        if match:
            names = clean_field(re.sub(r'\s*\([^)]*\)', '', match[1]))
            if 8 <= len(names) <= 150:
                panels.append(names.title() if names.isupper() else names)
    # Prefer the full judicial header over a notification header that can truncate it.
    return next(iter(courts or labelled_courts), ''), next(iter(panels or judges), '')


def hearing_location(context):
    context = re.sub(r'\bno\s+[^,.;]{0,65}?(?:zoom|google meet|microsoft teams|presencial|virtual)\b', '', context)
    for label, pattern in PLATFORMS.items():
        if re.search(pattern, context):
            return label
    if re.search(r'\b(?:de manera virtual|modalidad virtual|audiencia virtual)\b', context):
        return 'Virtual'
    room = re.search(r'\bsala\s+(?:n(?:ro|o)?[.°º]*\s*)?([0-9]{1,3})\b', context)
    if room:
        return f'Sala {room[1]}'
    if re.search(r'\b(?:de manera presencial|modalidad presencial|audiencia presencial)\b', context):
        return 'Presencial'
    return ''


def appointment(context, span):
    _, end, day = span
    hour = HOUR.match(context, end)
    if not hour:
        return day
    hours, minutes, period = int(hour[1]), int(hour[2] or 0), hour[3]
    if minutes >= 60 or (period and not 1 <= hours <= 12):
        return day
    if period:
        hours = hours % 12 + (12 if period == 'p' else 0)
    return f'{day}T{hours:02}:{minutes:02}:00'


def matches_time(when, target):
    return target == when.isoformat() or target == when.date().isoformat()


def hearing_fields(pages, cancellations=None, changes=None):
    appointments = []
    rescheduled = []
    for page_index, page in enumerate(pages):
        lines = [' '.join(line.split()) for line in normalized_text(page).splitlines()]
        text = ' '.join(line for line in lines if line)
        if text and page_index + 1 < len(pages):
            # Only bridge an immediate time continuation, never a second notice or a stamp.
            following = ' '.join(normalized_text(pages[page_index + 1][:180]).split())
            if re.match(r'^a (?:la|las) \d', following) and HOUR.match(following):
                text += ' ' + following
        notices = [(match.start(), match.end(), 'reprogram' in match[0])
                   for match in SCHEDULING.finditer(text) if not negated(text, match.start())]
        offset = 0
        for line in filter(None, lines):
            if match := HEARING_LABEL.match(line):
                notices.append((offset, offset+match.end(), False))
            offset += len(line) + 1
        cancelled = [match for match in CANCELLATION.finditer(text) if not negated(text, match.start())]
        notices.extend((match.start(), match.end(), None) for match in cancelled)
        notices.sort()
        for index, (start, end, replacement) in enumerate(notices):
            stop = notices[index+1][0] if index+1 < len(notices) else len(text)
            context = text[end:min(stop, end+230)]
            context = re.sub(r'\b([ap])\.\s*m\b\.?', r'\1m', context)
            context = END_OF_NOTICE.split(context, maxsplit=1)[0]
            dates_found = list(date_spans(context))
            if replacement is None:
                clause = text[start:end]
                inside = next(date_spans(clause), None)
                day = appointment(clause, inside) if inside else appointment(context, dates_found[0]) if dates_found else None
                for group in (appointments, rescheduled):
                    group[:] = [item for item in group if day and not matches_time(item[0], day)]
                if cancellations is not None:
                    cancellations.append(day)
                continue
            if not dates_found:
                continue
            previous_date = None
            if replacement and len(dates_found) > 1:
                between = context[dates_found[0][1]:dates_found[1][0]]
                if re.search(r'\b(?:para|al)\b', between):
                    previous_date = appointment(context, dates_found[0])
                    dates_found = dates_found[1:]
            if len(dates_found) > 1:
                context = context[:dates_found[1][0]]
            value = appointment(context, dates_found[0])
            room = hearing_location(context[dates_found[0][0]:])
            if replacement:
                if changes is not None:
                    changes.append({'from': previous_date, 'at': value, 'room': room})
                if previous_date and (appointments or rescheduled) and not any(
                        matches_time(t, previous_date) for t, _ in appointments + rescheduled):
                    continue
                rescheduled.clear()
                appointments.clear()
            if 'T' in value:
                target = rescheduled if replacement else appointments
                target.append((datetime.fromisoformat(value), room))
    appointments = rescheduled or appointments
    dates = ordered_values([when for when, _ in appointments])
    if len(dates) != 1:
        return None, ''
    locations = ordered_values([location for _, location in appointments])
    return dates[0], locations[0] if len(locations) == 1 else ''


def schedule_review(current, documents):
    """Follow dated changes regardless of upload order, stopping at ambiguous branches."""
    cancelled = {}
    outgoing = {}
    warnings = []
    for doc in documents:
        coverage = (doc['stage_analysis'] or {}).get('_coverage') or {}
        for stamp in coverage.get('cancellations', []):
            cancelled.setdefault(stamp, []).append(doc['filename'])
        changes = coverage.get('changes', [])
        if coverage.get('change'):  # Documents analyzed before multiple changes were supported.
            changes = [coverage['change']]
        for change in changes:
            if 'T' not in change['at']:
                day = datetime.fromisoformat(change['at']).strftime('%d/%m/%Y')
                warnings.append(f'{doc["filename"]} indica una reprogramación al {day} sin hora válida. Verifica el PDF.')
            outgoing.setdefault(change['from'], {})[(change['at'], change['room'])] = doc

    def lookup(table, when):
        return [table.get(when.isoformat()), table.get(when.date().isoformat())]

    if not current:
        return [], [], warnings
    sources = [name for names in lookup(cancelled, current) if names for name in names]
    proposals = []
    visited = set()
    when = current
    consumed = set()
    while when not in visited:
        visited.add(when)
        candidates = {}
        for source in (when.isoformat(), when.date().isoformat()):
            if source in consumed:
                continue
            group = outgoing.get(source)
            if group:
                candidates.update(group)
                consumed.add(source)
        # A notice without a room corroborates the more detailed one at the same time.
        for stamp, room in list(candidates):
            if room:
                candidates.pop((stamp, ''), None)
        if len(visited) == 1:
            candidates = {key: doc for key, doc in candidates.items() if key[0] != current.isoformat()}
        if not candidates:
            break
        proposals = []
        if len(candidates) > 1:
            warnings.append('Hay reprogramaciones contradictorias. Revisa los documentos antes de cambiar la fecha.')
            break
        (stamp, room), doc = next(iter(candidates.items()))
        if 'T' not in stamp:
            break
        when = datetime.fromisoformat(stamp)
        if when in visited:
            if len(visited) > 1:
                warnings.append('Las reprogramaciones se contradicen. Verifica la fecha en los documentos.')
            break
        blocked = [name for names in lookup(cancelled, when) if names for name in names]
        if blocked:
            warnings.append(f'La fecha propuesta del {when:%d/%m/%Y · %H:%M} figura cancelada en {", ".join(blocked)}.')
        else:
            proposals = [(doc, when, room)]
    return sources, proposals, warnings


def detect_sheet(pages, drafts):
    court, judge = header_fields(pages)
    cancellations = []
    changes = []
    hearing_at, location = hearing_fields(pages, cancellations, changes)
    formalizations = ordered_values([item['date'] for item in drafts if item['code'] == 'formalizacion'])
    return {
        'court': court, 'judge': judge,
        'formalization_date': formalizations[0] if len(formalizations) == 1 else None,
        'hearing_at': hearing_at, 'hearing_location': location, 'cancellations': cancellations,
        'changes': changes,
    }
