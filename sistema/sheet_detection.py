"""Find case-sheet fields in judicial PDFs without assuming missing dates."""

from datetime import datetime
import re

from .activity_detection import date_spans, normalized_text


COURT_NAME = re.compile(r'^(?:\d+\s*[°ºª.]?\s*)?(?:juzgado|juz\.|tribunal)\s+\S', re.I)
JUDICIAL_PANEL = re.compile(r'\ba cargo de los magistrados\s*:\s*([^;:]{18,240});', re.I)
SCHEDULING = re.compile(
    r'\b(?:senal[ea]se|se senala|se senalo|program[ea]se|se programa|se programo|'
    r'fij[ea]se|se fija|se fijo|cit[ea]se|se cita)\b[^.;]{0,75}?\baudiencia\b',
)
HEARING_LABEL = re.compile(r'^\s*audiencia(?: de [^:]{1,45})?\s*:', re.M)
HOUR = re.compile(
    r'\s*[,–-]?\s*(?:(?:a\s+(?:la|las|horas)|hora(?:s)?\s*:?|a)\s*)?'
    r'\b([01]?\d|2[0-3])[:.](\d{2})(?![:.]?\d)\b(?:\s*([ap])\.?\s*m\.?)?'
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


def hearing_fields(pages):
    appointments = []
    for page in pages:
        lines = [' '.join(line.split()) for line in normalized_text(page).splitlines()]
        text = ' '.join(line for line in lines if line)
        neighbourhoods = [text[match.end():match.end()+230] for match in SCHEDULING.finditer(text)]
        neighbourhoods.extend(line[match.end():] for line in lines if (match := HEARING_LABEL.match(line)))
        for context in neighbourhoods:
            context = re.sub(r'\b([ap])\.\s*m\b\.?', r'\1m', context)
            context = END_OF_NOTICE.split(context, maxsplit=1)[0]
            dates_found = list(date_spans(context))
            if not dates_found:
                continue
            _, end, hearing_date = dates_found[0]
            if len(dates_found) > 1:
                context = context[:dates_found[1][0]]
            if hour := HOUR.match(context, end):
                hours, minutes, period = int(hour[1]), int(hour[2]), hour[3]
                if minutes < 60 and (not period or 1 <= hours <= 12):
                    if period:
                        hours = hours % 12 + (12 if period == 'p' else 0)
                    when = datetime.fromisoformat(f'{hearing_date}T{hours:02}:{minutes:02}')
                    appointments.append((when, hearing_location(context)))
    dates = ordered_values([when for when, _ in appointments])
    if len(dates) != 1:
        return None, ''
    locations = ordered_values([location for _, location in appointments])
    return dates[0], locations[0] if len(locations) == 1 else ''


def detect_sheet(pages, drafts):
    court, judge = header_fields(pages)
    hearing_at, location = hearing_fields(pages)
    formalizations = ordered_values([item['date'] for item in drafts if item['code'] == 'formalizacion'])
    return {
        'court': court, 'judge': judge,
        'formalization_date': formalizations[0] if len(formalizations) == 1 else None,
        'hearing_at': hearing_at, 'hearing_location': location,
    }
