from http.client import HTTPSConnection, HTTPException
from io import BytesIO
import re
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

from werkzeug.datastructures import FileStorage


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


def download_drive_pdf(link, limit):
    address = urlsplit(normalize_drive_link(link))
    params = {'id': DRIVE_FILE_PATH.fullmatch(address.path)[1], 'export': 'download', 'confirm': 't'}
    if address.query:
        params['resourcekey'] = parse_qs(address.query)['resourcekey'][0]
    # Only contact Drive's download host. Login redirects require user authorization.
    connection = HTTPSConnection('drive.usercontent.google.com', timeout=10)
    deadline = monotonic() + 30
    try:
        connection.request('GET', '/download?' + urlencode(params))
        with connection.getresponse() as response:
            if response.status != 200 or response.headers.get_content_type() == 'text/html':
                raise ValueError('Google Drive no entregó el PDF. Revisa el enlace y los permisos. '
                                 'Puedes seleccionar el PDF con tu cuenta o completar los campos manualmente.')
            if response.length is not None and response.length > limit:
                raise ValueError('El PDF de Drive supera los 20 MiB.')
            stream = BytesIO()
            while chunk := response.read1(64 * 1024):
                if monotonic() > deadline:
                    raise TimeoutError
                if stream.tell() + len(chunk) > limit:
                    raise ValueError('El PDF de Drive supera los 20 MiB.')
                stream.write(chunk)
            if response.length:
                raise ValueError('La descarga de Drive quedó incompleta. Vuelve a pegar el enlace.')
            filename = response.headers.get_filename() or 'PDF de Google Drive.pdf'
            if not filename.lower().endswith('.pdf'):
                filename += '.pdf'
            stream.seek(0)
            return FileStorage(stream=stream, filename=filename)
    except (OSError, HTTPException) as error:
        raise ValueError('No se pudo conectar con Google Drive. Vuelve a pegar el enlace.') from error
    finally:
        connection.close()
