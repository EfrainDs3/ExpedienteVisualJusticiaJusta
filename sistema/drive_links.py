import re
from urllib.parse import parse_qs, urlencode, urlsplit


DRIVE_VALUE = re.compile(r'[A-Za-z0-9_-]{1,200}')
DRIVE_FILE_PATH = re.compile(r'/file/d/([A-Za-z0-9_-]{1,200})(?:/(?:view|preview|edit))?/?')


def normalize_drive_link(value):
    """Construct a Drive viewer URL from a copied file link."""
    message = 'Pega el enlace de un archivo de Google Drive. En Drive, abre Compartir → Copiar enlace.'
    link = value.strip()
    if len(link) > 2000 or any(ord(character) < 32 for character in link):
        raise ValueError(message)
    try:
        parsed = urlsplit(link)
        query = parse_qs(parsed.query, max_num_fields=24)
    except ValueError:
        raise ValueError(message) from None
    if parsed.scheme != 'https' or parsed.netloc.lower() != 'drive.google.com':
        raise ValueError(message)
    path = DRIVE_FILE_PATH.fullmatch(parsed.path)
    file_id = path[1] if path else query.get('id', [''])[0] if parsed.path.rstrip('/') == '/open' else ''
    if not DRIVE_VALUE.fullmatch(file_id):
        raise ValueError(message)
    address = f'https://drive.google.com/file/d/{file_id}/view'
    key = query.get('resourcekey', [''])[0]
    if key:
        if not DRIVE_VALUE.fullmatch(key):
            raise ValueError(message)
        address += '?' + urlencode({'resourcekey': key})
    return address
