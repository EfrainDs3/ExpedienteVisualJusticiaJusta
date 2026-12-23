from datetime import date, datetime, timedelta
from functools import wraps
from hashlib import sha256
from io import BytesIO
import os
import re
import secrets
import sys

import click
import psycopg
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file,
    session, url_for,
)
from pypdf import PdfReader, PdfWriter
from werkzeug.security import check_password_hash, generate_password_hash

from .drive_links import download_drive_pdf, normalize_drive_link
from .intake import analyze_pdf, suggest_case


STAGES = {
    'preliminar': 'Preliminar',
    'preparatoria': 'Investigación preparatoria',
    'intermedia': 'Intermedia',
    'juicio': 'Juicio oral',
}
HEARING_SECTIONS = {'apertura': 'Alegato de apertura', 'prueba': 'Prueba documental', 'cierre': 'Alegato de cierre'}
PDF_LIMIT = 20 * 1024 * 1024
USERNAME = re.compile(r'[a-z0-9][a-z0-9._-]{2,49}')


def db():
    if 'db' not in g:
        g.db = psycopg.connect('', autocommit=True, row_factory=dict_row, connect_timeout=5)
    return g.db


def case_access(case_id, owner=False):
    case = db().execute('''
        SELECT c.*, m.role FROM cases c
        JOIN case_members m ON m.case_id = c.id
        WHERE c.id = %s AND m.user_id = %s
    ''', (case_id, g.user['id'])).fetchone()
    if case is None or (owner and case['role'] != 'owner'):
        abort(404)
    return case


def require_login(view):
    @wraps(view)
    def authenticated(*args, **kwargs):
        if g.user is None:
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return authenticated


def fields(specification):
    values = {}
    for name, label, limit, required in specification:
        value = request.form.get(name, '').strip()
        if (required and not value) or len(value) > limit or '\0' in value:
            raise ValueError(f'Revisa «{label}» (máximo {limit} caracteres).')
        values[name] = value
    return values


def list_documents(case_id):
    return db().execute('''
        SELECT id, filename, page_count, size_bytes, stage_analysis, activity_analysis_at, drive_url FROM documents
        WHERE case_id = %s ORDER BY id DESC
    ''', (case_id,)).fetchall()


def document_upload(file):
    name = file.filename.replace('\\', '/').rsplit('/', 1)[-1].strip()
    content = file.stream.read(PDF_LIMIT + 1)
    if len(content) > PDF_LIMIT:
        raise ValueError('Cada PDF puede pesar hasta 20 MiB.')
    if not name.lower().endswith('.pdf') or not content.startswith(b'%PDF-'):
        raise ValueError('Selecciona archivos PDF válidos.')
    name = ''.join(character for character in name if character.isprintable())
    if len(name) > 255:
        raise ValueError('Un nombre de archivo supera los 255 caracteres.')
    try:
        reader = PdfReader(BytesIO(content))
        pages = len(reader.pages) if not reader.is_encrypted else 0
    except Exception:
        raise ValueError(f'No se pudo leer «{name}».') from None
    if pages < 1:
        raise ValueError(f'«{name}» debe tener páginas y abrir sin contraseña.')
    return name, pages, content


def save_pdf_drafts(connection, case_id, document_id, file, drafts, user_id):
    if not drafts:
        return 0
    name, _, content = file
    digest = sha256(content).hexdigest()
    # Older PDFs had one key per type and date. Preserve the original review decision
    # on its source page when the same PDF yields more than one record.
    keys = []
    candidates = {}
    by_source = {}
    for draft in drafts:
        base = f'{digest}:{draft["code"]}:{draft["date"]}'
        suffix = sha256(draft['identity'].encode()).hexdigest()[:24]
        key = f'{base}:{suffix}'
        keys.append(key)
        candidates.setdefault(base, {}).setdefault(draft['page'], key)
        by_source.setdefault((draft['code'], suffix), []).append((key, draft))
    previous = connection.execute('''
        SELECT pdf_key, page_from FROM activities WHERE case_id=%s AND pdf_key = ANY(%s)
    ''', (case_id, list(candidates))).fetchall()
    for row in previous:
        old_key = row['pdf_key']
        pages = candidates[old_key]
        new_key = pages.get(row['page_from'], next(iter(pages.values())))
        connection.execute('UPDATE activities SET pdf_key=%s WHERE case_id=%s AND pdf_key=%s',
                           (new_key, case_id, old_key))
    # Reconcile a corrected date by the same numbered act or PDF position.
    # Only refresh untouched machine drafts. Keep prior reviews and edits.
    previous = connection.execute('''
        SELECT id, pdf_key, page_from, title, summary, excerpt, event_date, stage, pdf_state
        FROM activities WHERE case_id=%s AND pdf_key LIKE %s FOR UPDATE
    ''', (case_id, digest + ':%')).fetchall()
    existing = {row['pdf_key'] for row in previous}
    for row in previous:
        parts = row['pdf_key'].split(':')
        if len(parts) != 4:
            continue
        _, code, old_date, suffix = parts
        matches = by_source.get((code, suffix), [])
        if len(matches) != 1:
            continue
        key, draft = matches[0]
        if key != row['pdf_key'] and key in existing:
            continue
        old_summary = f'Detectada en {name}, página {draft["page"]}. Revisa la fecha y la etapa con el original.'
        if (row['pdf_state'] == 'draft' and row['event_date'].isoformat() == old_date
                and row['stage'] == draft['stage'] and row['title'] == draft['title']
                and row['page_from'] == draft['page'] and row['summary'] == old_summary and not row['excerpt']):
            connection.execute('''
                UPDATE activities SET pdf_key=%s, event_date=%s, excerpt=%s, summary=%s WHERE id=%s
            ''', (key, date.fromisoformat(draft['date']), draft['excerpt'], draft_summary(name, draft), row['id']))
        existing.add(key)
    created = 0
    for draft, key in zip(drafts, keys):
        if key in existing:
            continue
        date_from_pdf = date.fromisoformat(draft['date'])
        result = connection.execute('''
            INSERT INTO activities (case_id, created_by, stage, event_date, title, kind, summary, excerpt,
                                    document_id, page_from, pdf_key, pdf_state)
            SELECT %s, %s, %s, %s, %s, 'Referencia documental', %s, %s, %s, %s, %s, 'draft'
            WHERE NOT EXISTS (
                SELECT 1 FROM activities WHERE case_id=%s AND document_id=%s AND page_from=%s
                  AND stage=%s AND event_date=%s AND title=%s AND pdf_key IS NULL
            )
            ON CONFLICT (case_id, pdf_key) DO NOTHING
        ''', (case_id, user_id, draft['stage'], date_from_pdf, draft['title'],
              draft_summary(name, draft), draft['excerpt'],
              document_id, draft['page'], key, case_id, document_id, draft['page'], draft['stage'], date_from_pdf,
              draft['title']))
        created += result.rowcount
    return created


def draft_summary(name, draft):
    return (f'Detectada en {name}, página {draft["page"]}. '
            f'Confianza de la detección por reglas: {draft["confidence"].lower()}. '
            'Revisa la fecha y la etapa con el original.')


def validate_pdf_for_case(connection, case_id, file, report):
    case = connection.execute('''
        SELECT reference FROM cases WHERE id=%s FOR UPDATE
    ''', (case_id,)).fetchone()
    if case is None:
        abort(404)
    report.validate_reference(case['reference'], file[0])


def store_document(connection, case_id, file, report):
    name, pages, content = file
    validate_pdf_for_case(connection, case_id, file, report)
    document = connection.execute('''
        INSERT INTO documents (case_id, filename, page_count, size_bytes, uploaded_by, stage_analysis, activity_analysis_at)
        VALUES (%s, %s, %s, %s, %s, %s, now()) RETURNING id
    ''', (case_id, name, pages, len(content), g.user['id'], Jsonb(report.stored_analysis()))).fetchone()
    connection.execute('INSERT INTO document_contents VALUES (%s, %s)', (document['id'], content))
    fill_case_sheet(connection, case_id, report.sheet)
    return save_pdf_drafts(connection, case_id, document['id'], file, report.drafts, g.user['id'])


def fill_case_sheet(connection, case_id, sheet):
    if not any(sheet.values()):
        return
    updated = connection.execute('''
        UPDATE cases SET court=COALESCE(NULLIF(court, ''), %(court)s),
            judge=COALESCE(NULLIF(judge, ''), %(judge)s),
            formalization_date=COALESCE(formalization_date, %(formalization_date)s),
            hearing_at=CASE WHEN hearing_at IS NULL AND hearing_location IN ('', %(hearing_location)s)
                            THEN %(hearing_at)s ELSE hearing_at END,
            hearing_location=CASE WHEN hearing_location='' AND %(hearing_at)s::timestamp IS NOT NULL
                                       AND (hearing_at IS NULL OR hearing_at=%(hearing_at)s)
                                  THEN %(hearing_location)s ELSE hearing_location END
        WHERE id=%(id)s
        RETURNING hearing_at, hearing_location
    ''', dict(sheet, formalization_date=date.fromisoformat(sheet['formalization_date']) if sheet['formalization_date'] else None,
              id=case_id)).fetchone()
    if sheet['hearing_at'] and (updated['hearing_at'] != sheet['hearing_at'] or
                                (sheet['hearing_location'] and updated['hearing_location'] != sheet['hearing_location'])):
        flash('La audiencia detectada difiere de la ficha. Revisa la fecha y el lugar en «Editar ficha».')


def save_drive_document(connection, case_id, name, address, file=None, report=None):
    if report:
        validate_pdf_for_case(connection, case_id, file, report)
    document = connection.execute('''
        INSERT INTO documents (case_id, filename, drive_url, uploaded_by, stage_analysis, activity_analysis_at)
        VALUES (%s, %s, %s, %s, %s, CASE WHEN %s THEN now() END) RETURNING id
    ''', (case_id, name or 'PDF de Google Drive', address, g.user['id'],
          Jsonb(report.stored_analysis()) if report else None, bool(report))).fetchone()
    if report:
        fill_case_sheet(connection, case_id, report.sheet)
        save_pdf_drafts(connection, case_id, document['id'], file, report.drafts, g.user['id'])


def pdf_response(content, name):
    return send_file(BytesIO(content), mimetype='application/pdf', download_name=name,
                     conditional=True, etag=False)


def create_app():
    app = Flask(__name__)
    secret = os.environ.get('APP_SECRET', '')
    if len(secret) < 32:
        raise RuntimeError('Configura APP_SECRET con al menos 32 caracteres aleatorios.')
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_NAME='expediente_privado',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('APP_COOKIE_SECURE') == '1',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=65 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=128 * 1024,
        MAX_FORM_PARTS=30,
    )
    dummy_hash = generate_password_hash(secrets.token_hex(32))
    drive = {key: os.environ.get(variable, '').strip() for key, variable in (
        ('client_id', 'GOOGLE_DRIVE_CLIENT_ID'), ('api_key', 'GOOGLE_DRIVE_API_KEY'),
        ('project_number', 'GOOGLE_DRIVE_PROJECT_NUMBER'),
    )}
    drive_config = drive if all(drive.values()) else None

    @app.teardown_appcontext
    def close_db(_error):
        connection = g.pop('db', None)
        if connection is not None:
            connection.close()

    @app.before_request
    def prepare_request():
        if request.endpoint == 'static':
            return
        g.user = None
        if 'user_id' in session:
            g.user = db().execute('''
                SELECT id, username FROM users WHERE id = %s AND session_version = %s
            ''', (session['user_id'], session.get('version'))).fetchone()
            if g.user is None:
                session.clear()
        if request.method == 'POST':
            if g.user is None and request.endpoint != 'login':
                return redirect(url_for('login'), code=303)
            if request.endpoint in ('case_create', 'case_pdf_analysis'):
                request.max_content_length = PDF_LIMIT + 256 * 1024
            expected = session.get('csrf', '')
            supplied = request.form.get('csrf', '')
            if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
                abort(400, 'El formulario venció. Abre la página de nuevo y vuelve a intentarlo.')

    @app.context_processor
    def template_context():
        def csrf_token():
            if 'csrf' not in session:
                session['csrf'] = secrets.token_urlsafe(32)
            return session['csrf']
        return {'csrf_token': csrf_token, 'stages': STAGES, 'hearing_sections': HEARING_SECTIONS, 'drive': drive_config}

    @app.after_request
    def private_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
        policy = {directive: "'self'" for directive in ('style-src', 'img-src', 'frame-src', 'script-src',
                                                       'connect-src', 'form-action', 'frame-ancestors')}
        policy.update({'default-src': "'none'", 'base-uri': "'none'", 'font-src': "'self'"})
        if drive_config and request.endpoint in ('case_create', 'case_view') and response.mimetype == 'text/html':
            policy['script-src'] += ' https://accounts.google.com/gsi/client https://apis.google.com https://www.gstatic.com'
            policy['style-src'] += ' https://accounts.google.com/gsi/style https://docs.google.com https://www.gstatic.com'
            policy['frame-src'] += ' https://accounts.google.com/gsi/ https://docs.google.com https://drive.google.com https://picker.googleapis.com'
            policy['connect-src'] += ' https://accounts.google.com/gsi/ https://www.googleapis.com'
            response.headers['Cross-Origin-Opener-Policy'] = 'same-origin-allow-popups'
            response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['Content-Security-Policy'] = '; '.join(f'{key} {value}' for key, value in policy.items())
        if request.endpoint != 'static':
            response.headers['Cache-Control'] = 'private, no-store'
        return response

    @app.errorhandler(400)
    def bad_request(error):
        return render_template('error.html', title='Revisa el formulario', message=error.description), 400

    @app.errorhandler(404)
    def not_found(_error):
        return render_template('error.html', title='Página no disponible', message='Revisa el enlace o vuelve a tus expedientes.'), 404

    @app.errorhandler(413)
    def too_large(_error):
        message = ('El PDF puede pesar hasta 20 MiB.' if request.endpoint in ('case_create', 'case_pdf_analysis')
                   else 'Sube hasta cuatro PDF por vez, con un máximo de 20 MiB por PDF y 64 MiB por carga.')
        if request.accept_mimetypes.best == 'application/json':
            return jsonify(error=message), 413
        return render_template('error.html', title='Carga demasiado grande', message=message), 413

    @app.errorhandler(422)
    def unavailable_preview(_error):
        return render_template('error.html', title='Vista previa no disponible', message='Abre el PDF original desde la ficha de la actuación.'), 422

    @app.cli.command('usuario')
    @click.argument('action', type=click.Choice(['crear', 'cambiar-clave']))
    @click.argument('username')
    @click.option('--password-stdin', is_flag=True)
    def manage_user(action, username, password_stdin):
        """Crea una cuenta o cambia la contraseña de una existente."""
        username = username.strip().lower()
        if not USERNAME.fullmatch(username):
            raise click.ClickException('Usuario inválido. Usa 3 a 50 letras ASCII, números, puntos, guiones o guiones bajos.')
        password = sys.stdin.readline().rstrip('\r\n') if password_stdin else click.prompt(
            'Contraseña', hide_input=True, confirmation_prompt=True,
        )
        if not 1 <= len(password) <= 256:
            raise click.ClickException('Ingresa una contraseña de hasta 256 caracteres.')
        password_hash = generate_password_hash(password)
        if action == 'crear':
            try:
                db().execute('INSERT INTO users (username, password_hash) VALUES (%s, %s)', (username, password_hash))
            except UniqueViolation:
                raise click.ClickException('Ese usuario ya existe.') from None
        else:
            result = db().execute('''
                UPDATE users SET password_hash = %s, session_version = session_version + 1 WHERE username = %s
            ''', (password_hash, username))
            if not result.rowcount:
                raise click.ClickException('Ese usuario no existe.')
        click.echo(f'Cuenta preparada: {username}')

    @app.route('/ingresar', methods=['GET', 'POST'])
    def login():
        if g.user:
            return redirect(url_for('case_list'))
        if request.method == 'GET':
            return render_template('login.html')
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        if not USERNAME.fullmatch(username) or not 1 <= len(password) <= 256:
            return render_template('login.html', error='Usuario o contraseña incorrectos.'), 401
        source = request.remote_addr or 'unknown'
        connection = db()
        with connection.transaction():
            connection.execute('DELETE FROM login_attempts WHERE expires_at < now()')
            result = connection.execute('''
                INSERT INTO login_attempts (source, attempts, expires_at)
                VALUES (%s, 1, now() + interval '10 minutes')
                ON CONFLICT (source) DO UPDATE SET attempts = LEAST(login_attempts.attempts + 1, 26)
                RETURNING attempts
            ''', (source,)).fetchone()
        if result['attempts'] > 25:
            return render_template('login.html', error='Hay demasiados intentos. Vuelve a intentarlo dentro de unos minutos.'), 429
        user = connection.execute('SELECT * FROM users WHERE username = %s', (username,)).fetchone()
        valid = check_password_hash(user['password_hash'] if user else dummy_hash, password)
        if not valid or user is None:
            return render_template('login.html', error='Usuario o contraseña incorrectos.'), 401
        connection.execute('DELETE FROM login_attempts WHERE source = %s', (source,))
        session.clear()
        session.update(user_id=user['id'], version=user['session_version'], permanent=True)
        return redirect(url_for('case_list'), code=303)

    @app.post('/salir')
    @require_login
    def logout():
        session.clear()
        return redirect(url_for('login'), code=303)

    @app.route('/')
    @require_login
    def case_list():
        cases = db().execute('''
            SELECT c.*, m.role FROM cases c JOIN case_members m ON m.case_id = c.id
            WHERE m.user_id = %s ORDER BY c.created_at DESC, c.id DESC
        ''', (g.user['id'],)).fetchall()
        return render_template('cases.html', cases=cases)

    @app.route('/expedientes/<int:case_id>/eliminar', methods=['GET', 'POST'])
    @require_login
    def case_delete(case_id):
        if request.method == 'GET':
            return render_template('delete_case.html', case=case_access(case_id, owner=True))
        if request.form.get('confirmation') != 'delete':
            abort(400, 'Confirma la eliminación desde el expediente que deseas borrar.')
        deleted = db().execute('''
            DELETE FROM cases AS c USING case_members AS m
            WHERE c.id = %s AND m.case_id = c.id AND m.user_id = %s AND m.role = 'owner'
            RETURNING c.id
        ''', (case_id, g.user['id'])).fetchone()
        if deleted is None:
            abort(404)
        flash('Expediente eliminado.')
        return redirect(url_for('case_list'), code=303)

    @app.route('/expedientes/nuevo', methods=['GET', 'POST'])
    @require_login
    def case_create():
        error = None
        if request.method == 'POST':
            json_response = request.accept_mimetypes.best == 'application/json'
            try:
                data = fields([('reference', 'Número de expediente', 80, True), ('title', 'Título', 250, True),
                               ('summary', 'Resumen', 10000, False), ('drive_link', 'Enlace de Google Drive', 2000, False),
                               ('drive_title', 'Nombre del PDF de Drive', 255, False)])
                drive_address = normalize_drive_link(data['drive_link']) if data['drive_link'] else None
                if data['drive_title'] and not drive_address:
                    raise ValueError('Pega el enlace de Drive para guardar el nombre del PDF.')
                selected = request.files.get('document')
                original = document_upload(selected) if selected and selected.filename else None
                drive_digest = request.form.get('drive_digest')
                from_drive = drive_address and drive_digest and not original
                if from_drive:
                    original = document_upload(download_drive_pdf(drive_address, PDF_LIMIT))
                    if sha256(original[2]).hexdigest() != drive_digest:
                        raise ValueError('El PDF de Drive cambió. Vuelve a pegar el enlace y revisa los datos.')
                report = analyze_pdf(original[2], original[1]) if original is not None else None
                connection = db()
                with connection.transaction():
                    result = connection.execute('''
                        INSERT INTO cases (created_by, reference, title, summary) VALUES (%s, %s, %s, %s) RETURNING id
                    ''', (g.user['id'], data['reference'], data['title'], data['summary'])).fetchone()
                    connection.execute('INSERT INTO case_members VALUES (%s, %s, %s)', (result['id'], g.user['id'], 'owner'))
                    if from_drive:
                        save_drive_document(connection, result['id'], data['drive_title'] or original[0],
                                            drive_address, original, report)
                    else:
                        if original is not None:
                            store_document(connection, result['id'], original, report)
                        if drive_address is not None:
                            save_drive_document(connection, result['id'], data['drive_title'], drive_address)
                target = url_for('case_view', case_id=result['id'])
                return (jsonify(location=target), 201) if json_response else redirect(target, code=303)
            except UniqueViolation:
                error = 'Ya tienes un expediente con ese número.'
            except ValueError as exception:
                error = str(exception)
            if json_response:
                return jsonify(error=error), 400
        return render_template('new_case.html', error=error), 400 if error else 200

    @app.post('/expedientes/leer-pdf')
    @require_login
    def case_pdf_analysis():
        selected = request.files.get('document')
        link = request.form.get('drive_link', '').strip()
        try:
            if link:
                selected = download_drive_pdf(link, PDF_LIMIT)
            if not selected or not selected.filename:
                return jsonify(error='Selecciona un PDF del expediente.'), 400
            name, pages, content = document_upload(selected)
        except ValueError as exception:
            return jsonify(error=str(exception)), 400
        suggestion = suggest_case(name, content, pages)
        if link:
            suggestion.update(drive_title=name, drive_digest=sha256(content).hexdigest())
        return jsonify(suggestion)

    @app.get('/expedientes/<int:case_id>')
    @require_login
    def case_view(case_id):
        case = case_access(case_id)
        stage = request.args.get('etapa', '')
        if stage and stage not in STAGES:
            abort(400, 'La etapa seleccionada no existe.')
        term = request.args.get('buscar', '').strip()[:200]
        activities = db().execute('''
            WITH repeated AS (
                SELECT stage, event_date, title
                FROM activities
                WHERE case_id=%(case)s AND pdf_key IS NOT NULL AND pdf_state IS DISTINCT FROM 'discarded'
                GROUP BY stage, event_date, title HAVING count(DISTINCT document_id) > 1
            )
            SELECT a.*, d.filename, (a.pdf_key IS NOT NULL AND r.title IS NOT NULL) AS possible_duplicate
            FROM activities a LEFT JOIN documents d ON d.id = a.document_id
            LEFT JOIN repeated r ON r.stage=a.stage AND r.event_date=a.event_date AND r.title=a.title
            WHERE a.case_id = %(case)s AND a.pdf_state IS DISTINCT FROM 'discarded' AND (%(stage)s = '' OR a.stage = %(stage)s)
              AND (%(term)s = '' OR strpos(lower(concat_ws(' ', a.title, a.kind, a.entity, a.folio, a.summary, a.excerpt)), lower(%(term)s)) > 0)
            ORDER BY a.event_date, a.id
        ''', {'case': case_id, 'stage': stage, 'term': term}).fetchall()
        counts = db().execute('''
            SELECT stage, count(*) FILTER (WHERE pdf_state IS DISTINCT FROM 'draft') AS total,
                   count(*) FILTER (WHERE pdf_state = 'draft') AS drafts
            FROM activities WHERE case_id = %s AND pdf_state IS DISTINCT FROM 'discarded' GROUP BY stage
        ''', (case_id,)).fetchall()
        documents = list_documents(case_id)
        stage_sources = {stage_id: [] for stage_id in STAGES}
        for document in documents:
            analysis = document['stage_analysis'] or {}
            document['coverage'] = analysis.get('_coverage')
            for stage_id in STAGES:
                if stage_id in analysis:
                    stage_sources[stage_id].append((document, analysis[stage_id]))
        hearing = {section: [] for section in HEARING_SECTIONS}
        for block in db().execute('''
            SELECT h.*, d.filename, d.drive_url FROM hearing_blocks h LEFT JOIN documents d ON d.id = h.document_id
            WHERE h.case_id = %s ORDER BY h.position, h.id
        ''', (case_id,)):
            hearing[block['section']].append(block)
        return render_template('case.html', case=case, activities=activities, documents=documents, stage_sources=stage_sources,
                               detected_stages=sum(bool(sources) for sources in stage_sources.values()),
                               counts={row['stage']: row['total'] for row in counts}, drafts={row['stage']: row['drafts'] for row in counts},
                               active_stage=stage, term=term, hearing=hearing)

    @app.route('/expedientes/<int:case_id>/ficha', methods=['GET', 'POST'])
    @require_login
    def case_sheet(case_id):
        case = case_access(case_id)
        error = None
        if request.method == 'POST':
            try:
                data = fields([('reference', 'Número de expediente', 80, True), ('title', 'Título', 250, True),
                               ('summary', 'Resumen', 10000, False), ('court', 'Tribunal o juzgado', 200, False),
                               ('judge', 'Juez o jueza', 150, False), ('hearing_location', 'Lugar o modalidad', 200, False),
                               ('hearing_scope', 'Alcance de la audiencia', 10000, False)])
                formalization = request.form.get('formalization_date', '')
                scheduling = request.form.get('hearing_at', '')
                try:
                    formalization_date = date.fromisoformat(formalization) if formalization else None
                    hearing_at = datetime.fromisoformat(scheduling) if scheduling else None
                    if (formalization_date and formalization_date.isoformat() != formalization) or (
                        hearing_at and hearing_at.isoformat(timespec='minutes') != scheduling
                    ):
                        raise ValueError
                except ValueError:
                    raise ValueError('Revisa la fecha de formalización y la fecha y hora de audiencia.') from None
                data.update(id=case_id, formalization_date=formalization_date, hearing_at=hearing_at)
                db().execute('''
                    UPDATE cases SET reference=%(reference)s, title=%(title)s, summary=%(summary)s,
                        court=%(court)s, judge=%(judge)s, hearing_location=%(hearing_location)s,
                        hearing_scope=%(hearing_scope)s, formalization_date=%(formalization_date)s, hearing_at=%(hearing_at)s
                    WHERE id=%(id)s
                ''', data)
                flash('Ficha actualizada.')
                return redirect(url_for('case_view', case_id=case_id, _anchor='ficha'), code=303)
            except UniqueViolation:
                error = 'Ya existe otro expediente con ese número para el mismo titular.'
            except ValueError as exception:
                error = str(exception)
        return render_template('case_sheet.html', case=case, error=error), 400 if error else 200

    @app.route('/expedientes/<int:case_id>/audiencia/nuevo', methods=['GET', 'POST'])
    @app.route('/expedientes/<int:case_id>/audiencia/<int:block_id>/editar', methods=['GET', 'POST'])
    @require_login
    def hearing_form(case_id, block_id=None):
        case = case_access(case_id)
        documents = list_documents(case_id)
        block = {'section': request.args.get('seccion', 'apertura'), 'position': 10}
        if block_id is not None:
            block = db().execute('SELECT * FROM hearing_blocks WHERE id = %s AND case_id = %s', (block_id, case_id)).fetchone()
            if block is None:
                abort(404)
        error = None
        if request.method == 'POST':
            try:
                data = fields([('title', 'Título', 200, True), ('cue', 'Idea para retomar', 500, False),
                               ('script', 'Texto para leer', 20000, True)])
                section = request.form.get('section')
                if section not in HEARING_SECTIONS:
                    raise ValueError('Selecciona una sección del guion.')
                try:
                    position = int(request.form.get('position', ''))
                    if not 1 <= position <= 999:
                        raise ValueError
                except ValueError:
                    raise ValueError('Ingresa un orden del 1 al 999.') from None
                document_id, page, _ = source_pages(documents)
                data.update(case_id=case_id, id=block_id, section=section, position=position, document_id=document_id, page_from=page)
                if block_id is None:
                    created = db().execute('''
                        INSERT INTO hearing_blocks (case_id, section, position, title, cue, script, document_id, page_from)
                        VALUES (%(case_id)s, %(section)s, %(position)s, %(title)s, %(cue)s, %(script)s, %(document_id)s, %(page_from)s)
                        RETURNING id
                    ''', data).fetchone()
                    block_id = created['id']
                else:
                    db().execute('''
                        UPDATE hearing_blocks SET section=%(section)s, position=%(position)s, title=%(title)s,
                            cue=%(cue)s, script=%(script)s, document_id=%(document_id)s, page_from=%(page_from)s
                        WHERE id=%(id)s AND case_id=%(case_id)s
                    ''', data)
                flash('Bloque del guion guardado.')
                return redirect(url_for('case_view', case_id=case_id, _anchor=f'bloque-{block_id}'), code=303)
            except ValueError as exception:
                error = str(exception)
        return render_template('hearing_form.html', case=case, block=block, block_id=block_id,
                               documents=documents, error=error), 400 if error else 200

    @app.get('/expedientes/<int:case_id>/audiencia/<int:block_id>')
    @require_login
    def hearing_read(case_id, block_id):
        case = case_access(case_id)
        block = db().execute('''
            SELECT h.*, d.filename, d.drive_url FROM hearing_blocks h LEFT JOIN documents d ON d.id = h.document_id
            WHERE h.id = %s AND h.case_id = %s
        ''', (block_id, case_id)).fetchone()
        if block is None:
            abort(404)
        return render_template('hearing_read.html', case=case, block=block)

    @app.post('/expedientes/<int:case_id>/etapas')
    @require_login
    def confirm_stages(case_id):
        case_access(case_id, owner=True)
        action = request.form.get('confirmation')
        if action not in ('confirm', 'clear'):
            abort(400)
        if action == 'confirm':
            db().execute('UPDATE cases SET stages_confirmed_by = %s, stages_confirmed_at = now() WHERE id = %s',
                         (g.user['id'], case_id))
            flash('Se registró tu confirmación de las cuatro etapas.')
        else:
            db().execute('UPDATE cases SET stages_confirmed_by = NULL, stages_confirmed_at = NULL WHERE id = %s', (case_id,))
            flash('Se retiró la confirmación manual de las etapas.')
        return redirect(url_for('case_view', case_id=case_id, _anchor='etapas'), code=303)

    @app.post('/expedientes/<int:case_id>/documentos')
    @require_login
    def upload_documents(case_id):
        case_access(case_id)
        uploads = [file for file in request.files.getlist('documents') if file.filename]
        try:
            if not 1 <= len(uploads) <= 4:
                raise ValueError('Selecciona entre uno y cuatro PDF por carga.')
            files = [document_upload(file) for file in uploads]
            if sum(len(content) for _, _, content in files) > 64 * 1024 * 1024:
                raise ValueError('La carga total puede pesar hasta 64 MiB.')
            reports = [analyze_pdf(content, pages) for _, pages, content in files]
            connection = db()
            with connection.transaction():
                created = sum(store_document(connection, case_id, file, report) for file, report in zip(files, reports))
            flash(f'PDF cargados: {len(files)}. Borradores de actuación: {created}.')
        except ValueError as exception:
            flash(str(exception), 'error')
        return redirect(url_for('case_view', case_id=case_id, _anchor='documentos'), code=303)

    @app.post('/expedientes/<int:case_id>/documentos/drive')
    @require_login
    def link_drive_document(case_id):
        case_access(case_id)
        try:
            values = fields([('drive_link', 'Enlace de Google Drive', 2000, True),
                             ('drive_title', 'Nombre del PDF de Drive', 255, False)])
            address = normalize_drive_link(values['drive_link'])
            save_drive_document(db(), case_id, values['drive_title'], address)
            flash('PDF vinculado desde Google Drive.')
        except UniqueViolation:
            flash('Ese archivo de Drive ya está vinculado a este expediente.', 'error')
        except ValueError as exception:
            flash(str(exception), 'error')
        return redirect(url_for('case_view', case_id=case_id, _anchor='documentos'), code=303)

    @app.post('/expedientes/<int:case_id>/documentos/<int:document_id>/etapas')
    @require_login
    def analyze_document_stages(case_id, document_id):
        case_access(case_id)
        document = db().execute('''
            SELECT d.filename, d.page_count, b.content FROM documents d
            JOIN document_contents b ON b.document_id = d.id
            WHERE d.case_id = %s AND d.id = %s
        ''', (case_id, document_id)).fetchone()
        if document is None:
            abort(404)
        file = (document['filename'], document['page_count'], document['content'])
        report = analyze_pdf(file[2], file[1])
        connection = db()
        try:
            with connection.transaction():
                validate_pdf_for_case(connection, case_id, file, report)
                updated = connection.execute('''
                    UPDATE documents SET stage_analysis = %s, activity_analysis_at = now() WHERE id = %s AND case_id = %s
                ''', (Jsonb(report.stored_analysis()), document_id, case_id))
                if not updated.rowcount:
                    abort(404)
                fill_case_sheet(connection, case_id, report.sheet)
                created = save_pdf_drafts(connection, case_id, document_id, file, report.drafts, g.user['id'])
            flash(f'Etapas con referencias: {len(report.stages)} de {len(STAGES)}. Borradores nuevos: {created}.')
        except ValueError as exception:
            flash(str(exception), 'error')
        return redirect(url_for('case_view', case_id=case_id, _anchor='etapas'), code=303)

    @app.get('/expedientes/<int:case_id>/documentos/<int:document_id>')
    @require_login
    def document_view(case_id, document_id):
        document = db().execute('''
            SELECT d.filename, d.drive_url, b.content FROM documents d
            LEFT JOIN document_contents b ON b.document_id = d.id
            JOIN case_members m ON m.case_id = d.case_id AND m.user_id = %s
            WHERE d.case_id = %s AND d.id = %s
        ''', (g.user['id'], case_id, document_id)).fetchone()
        if document is None:
            abort(404)
        if document['drive_url'] is not None:
            return redirect(document['drive_url'])
        if document['content'] is None:
            abort(404)
        return pdf_response(document['content'], document['filename'])

    @app.route('/expedientes/<int:case_id>/actuaciones/nueva', methods=['GET', 'POST'])
    @app.route('/expedientes/<int:case_id>/actuaciones/<int:activity_id>/editar', methods=['GET', 'POST'])
    @require_login
    def activity_form(case_id, activity_id=None):
        case = case_access(case_id)
        documents = list_documents(case_id)
        activity = {}
        if activity_id is not None:
            activity = db().execute('SELECT * FROM activities WHERE case_id = %s AND id = %s AND pdf_state IS DISTINCT FROM %s',
                                    (case_id, activity_id, 'discarded')).fetchone()
            if activity is None:
                abort(404)
        error = None
        if request.method == 'POST':
            try:
                data = fields([('title', 'Título', 300, True), ('kind', 'Tipo', 100, True),
                               ('entity', 'Persona o entidad', 250, False), ('folio', 'Folio', 120, False),
                               ('summary', 'Resumen', 10000, False), ('excerpt', 'Extracto', 20000, False)])
                stage = request.form.get('stage', '')
                if stage not in STAGES:
                    raise ValueError('Selecciona una etapa.')
                try:
                    date_text = request.form.get('event_date', '')
                    event_date = date.fromisoformat(date_text)
                    if event_date.isoformat() != date_text:
                        raise ValueError
                except ValueError:
                    raise ValueError('Ingresa una fecha válida.') from None
                doc, start, end = source_pages(documents)
                data.update(stage=stage, event_date=event_date, document_id=doc, page_from=start, page_to=end,
                            case_id=case_id, created_by=g.user['id'], id=activity_id)
                if activity_id is None:
                    result = db().execute('''
                        INSERT INTO activities (case_id, created_by, stage, event_date, title, kind, entity, folio,
                                                summary, excerpt, document_id, page_from, page_to)
                        VALUES (%(case_id)s, %(created_by)s, %(stage)s, %(event_date)s, %(title)s, %(kind)s,
                                %(entity)s, %(folio)s, %(summary)s, %(excerpt)s, %(document_id)s, %(page_from)s, %(page_to)s)
                        RETURNING id
                    ''', data).fetchone()
                    activity_id = result['id']
                else:
                    updated = db().execute('''
                        UPDATE activities SET stage=%(stage)s, event_date=%(event_date)s, title=%(title)s, kind=%(kind)s,
                            entity=%(entity)s, folio=%(folio)s, summary=%(summary)s, excerpt=%(excerpt)s,
                            document_id=%(document_id)s, page_from=%(page_from)s, page_to=%(page_to)s
                        WHERE case_id=%(case_id)s AND id=%(id)s AND pdf_state IS DISTINCT FROM 'discarded'
                    ''', data)
                    if not updated.rowcount:
                        abort(404)
                flash('Actuación guardada.')
                return redirect(url_for('activity_view', case_id=case_id, activity_id=activity_id), code=303)
            except ValueError as exception:
                error = str(exception)
        return render_template('activity_form.html', case=case, activity=activity, activity_id=activity_id,
                               documents=documents, error=error), 400 if error else 200

    @app.get('/expedientes/<int:case_id>/actuaciones/<int:activity_id>')
    @require_login
    def activity_view(case_id, activity_id):
        case = case_access(case_id)
        activity = db().execute('''
            SELECT a.*, d.filename, d.drive_url FROM activities a LEFT JOIN documents d ON d.id = a.document_id
            WHERE a.case_id = %s AND a.id = %s AND a.pdf_state IS DISTINCT FROM 'discarded'
        ''', (case_id, activity_id)).fetchone()
        if not activity:
            abort(404)
        return render_template('activity.html', case=case, activity=activity)

    @app.post('/expedientes/<int:case_id>/actuaciones/<int:activity_id>/revision')
    @require_login
    def activity_review(case_id, activity_id):
        case_access(case_id)
        action = request.form.get('decision')
        if action not in ('confirmed', 'discarded'):
            abort(400)
        updated = db().execute('''
            UPDATE activities SET pdf_state=%s WHERE case_id=%s AND id=%s AND pdf_state='draft'
        ''', (action, case_id, activity_id))
        if not updated.rowcount:
            abort(404)
        flash('Actuación confirmada.' if action == 'confirmed' else 'Borrador descartado.')
        return redirect(url_for('case_view', case_id=case_id, _anchor='cronologia'), code=303)

    @app.get('/expedientes/<int:case_id>/actuaciones/<int:activity_id>/paginas')
    @require_login
    def activity_preview(case_id, activity_id):
        source = db().execute('''
            SELECT a.page_from, a.page_to, b.content FROM activities a
            JOIN document_contents b ON b.document_id = a.document_id
            JOIN case_members m ON m.case_id = a.case_id AND m.user_id = %s
            WHERE a.case_id = %s AND a.id = %s AND a.page_from IS NOT NULL AND a.pdf_state IS DISTINCT FROM 'discarded'
        ''', (g.user['id'], case_id, activity_id)).fetchone()
        if source is None:
            abort(404)
        first = source['page_from']
        last = source['page_to'] or first
        output = BytesIO()
        try:
            reader = PdfReader(BytesIO(source['content']))
            writer = PdfWriter()
            writer.append(reader, pages=(first - 1, last), import_outline=False)
            writer.write(output)
        except Exception:
            abort(422)
        return pdf_response(output.getvalue(), f'Actuacion-{activity_id}-paginas.pdf')

    @app.route('/expedientes/<int:case_id>/acceso', methods=['GET', 'POST'])
    @require_login
    def case_members(case_id):
        case = case_access(case_id, owner=True)
        connection = db()
        error = None
        if request.method == 'POST':
            username = request.form.get('username', '').strip().lower()
            action = request.form.get('action')
            if not USERNAME.fullmatch(username) or action not in ('invite', 'revoke'):
                abort(400)
            if action == 'invite':
                result = connection.execute('''
                    INSERT INTO case_members (case_id, user_id, role)
                    SELECT %s, id, 'editor' FROM users WHERE username = %s
                    ON CONFLICT (case_id, user_id) DO NOTHING
                ''', (case_id, username))
                if not result.rowcount:
                    error = 'El usuario no existe o ya tiene acceso al expediente.'
                else:
                    flash('Acceso concedido.')
            else:
                connection.execute('''
                    DELETE FROM case_members m USING users u
                    WHERE m.case_id = %s AND m.role = 'editor' AND m.user_id = u.id AND u.username = %s
                ''', (case_id, username))
                flash('Acceso retirado.')
            if error is None:
                return redirect(url_for('case_members', case_id=case_id), code=303)
        members = connection.execute('''
            SELECT u.username, m.role FROM case_members m JOIN users u ON u.id = m.user_id
            WHERE m.case_id = %s ORDER BY m.role DESC, u.username
        ''', (case_id,)).fetchall()
        return render_template('members.html', case=case, members=members, error=error), 400 if error else 200

    return app


def source_pages(documents):
    selected = request.form.get('document_id', '')
    start_text = request.form.get('page_from', '')
    end_text = request.form.get('page_to', '')
    if not selected and not start_text and not end_text:
        return None, None, None
    document = next((item for item in documents if str(item['id']) == selected), None)
    if document is None:
        raise ValueError('Selecciona un PDF de este expediente para indicar páginas.')
    if not start_text and not end_text:
        return document['id'], None, None
    try:
        start = int(start_text)
        end = int(end_text) if end_text else None
    except ValueError:
        raise ValueError('Ingresa números de página válidos e indica la página inicial.') from None
    last = end if end is not None else start
    if not 1 <= start <= last <= 2_147_483_647:
        raise ValueError('Ingresa un rango de páginas válido.')
    if document['page_count'] is not None and last > document['page_count']:
        raise ValueError(f'El rango debe estar dentro de las {document["page_count"]} páginas del PDF.')
    return document['id'], start, end
