"""Durable PDF work. Only the worker performs OCR when the queue is enabled."""

from io import BytesIO
from uuid import uuid4
from time import sleep

from flask import abort, flash, g, get_flashed_messages, jsonify, redirect, render_template, request, session, url_for
from psycopg.types.json import Jsonb
from werkzeug.datastructures import FileStorage, ImmutableMultiDict
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Request

from . import PDF_LIMIT, case_access, db


OPERATIONS = {'case_create', 'case_pdf_analysis', 'upload_documents', 'link_drive_document', 'analyze_document_stages'}
FIELDS = ('reference', 'title', 'summary', 'drive_link', 'drive_title', 'drive_digest', 'annex')


def enqueue():
    operation = request.endpoint
    if operation not in OPERATIONS:
        return
    case_id = request.view_args.get('case_id')
    if case_id:
        case_access(case_id)
    field = 'documents' if operation == 'upload_documents' else 'document'
    files = [file for file in request.files.getlist(field) if file.filename]
    if operation == 'case_create' and not files and not request.form.get('drive_digest'):
        return
    if len(files) > (4 if field == 'documents' else 1):
        abort(400, 'Revisa la cantidad de archivos.')
    meta = {'args': request.view_args, 'form': {k: request.form[k] for k in FIELDS if k in request.form}, 'files': []}
    content = bytearray()
    for file in files:
        data = file.read(PDF_LIMIT + 1)
        if len(data) > PDF_LIMIT or len(content) + len(data) > 64 * 1024 * 1024:
            abort(413)
        meta['files'].append([field, file.filename, len(data)])
        content.extend(data)
    job = uuid4()
    with db().transaction():
        db().execute('SELECT pg_advisory_xact_lock(18432, 97)')
        count = db().execute('''
            SELECT count(*) AS total, count(*) FILTER (WHERE user_id=%s) AS mine
            FROM pdf_jobs WHERE finished_at IS NULL
        ''', (g.user['id'],)).fetchone()
        if count['total'] >= 32 or count['mine'] >= 8:
            message = 'La cola de PDF está llena. Espera a que termine una lectura y vuelve a intentarlo.'
            if request.accept_mimetypes.best == 'application/json':
                return jsonify(error=message), 429
            abort(400, message)
        db().execute('''
            INSERT INTO pdf_jobs(id,user_id,session_version,case_id,operation,parameters,payload)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
        ''', (job, g.user['id'], session['version'], case_id, operation, Jsonb(meta), bytes(content)))
    target = url_for('pdf_status', job=job)
    if operation == 'case_pdf_analysis' or request.accept_mimetypes.best == 'application/json':
        return jsonify(poll=target), 202
    return redirect(target, code=303)


def status(job):
    row = db().execute('''
        SELECT result,case_id FROM pdf_jobs WHERE id=%s AND user_id=%s AND session_version=%s
    ''', (job, g.user['id'], session['version'])).fetchone()
    if not row:
        abort(404)
    if row['case_id']:
        case_access(row['case_id'])
    wants_json = request.accept_mimetypes.best == 'application/json'
    result = row['result']
    if result is None:
        if wants_json:
            return jsonify(poll=request.path), 202
        return render_template('pdf_pending.html'), 202
    for category, message in result.get('messages', []):
        flash(message, category)
    body = result['body']
    if wants_json:
        return jsonify(body), result['status']
    if 'location' in body:
        return redirect(body['location'], code=303)
    return render_template('error.html', title='Lectura de PDF', message=body.get('error', 'Lectura terminada.')), result['status']


def process(app, job):
    # Reuse the same validated application commands, without storing session cookies or CSRF tokens.
    operation = job['operation']
    if operation not in OPERATIONS:
        abort(400)
    params = job['parameters']
    user = db().execute('SELECT id,username FROM users WHERE id=%s AND session_version=%s',
                        (job['user_id'], job['session_version'])).fetchone()
    if not user:
        abort(403)
    g.user = user
    files = []
    offset = 0
    for field, name, size in params['files']:
        files.append((field, FileStorage(BytesIO(job['payload'][offset:offset+size]), filename=name)))
        offset += size
    path = app.url_map.bind('localhost').build(operation, params['args'])
    environ = Request.from_values(path, method='POST', headers={'Accept': 'application/json'}).environ
    with app.request_context(environ):
        request.form = ImmutableMultiDict(params['form'])
        request.files = ImmutableMultiDict(files)
        response = app.make_response(app.view_functions[operation](**params['args']))
        if response.is_json:
            body, code = response.get_json(), response.status_code
        elif response.status_code == 303:
            body, code = {'location': response.location}, 200
        else:
            abort(400)
        if not db().execute('SELECT 1 FROM users WHERE id=%s AND session_version=%s FOR SHARE',
                            (user['id'], job['session_version'])).fetchone():
            abort(403)
        return dict(body=body, status=code, messages=get_flashed_messages(with_categories=True))


def run_one(app):
    # On disconnect Postgres rolls back both the command and its acknowledgement.
    with app.app_context(), db().transaction():
        connection = db()
        connection.execute("""DELETE FROM pdf_jobs WHERE id IN (
            SELECT id FROM pdf_jobs WHERE finished_at < now()-interval '20 minutes'
            OR (finished_at IS NULL AND created_at < now()-interval '2 hours')
            FOR UPDATE SKIP LOCKED)""")
        job = connection.execute('''
            SELECT * FROM pdf_jobs WHERE finished_at IS NULL ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
        ''').fetchone()
        if not job:
            return False
        try:
            with connection.transaction():
                result = process(app, job)
        except HTTPException as exc:
            result = dict(status=exc.code, body={'error': 'No se pudo continuar. Revisa el expediente y los permisos.'})
        except Exception as exc:
            app.logger.error('PDF job %s failed (%s)', job['id'], type(exc).__name__)
            result = dict(status=500, body={'error': 'No se completó el análisis. Vuelve a intentarlo.'})
        connection.execute('''
            UPDATE pdf_jobs SET result=%s, parameters=NULL, payload=NULL, finished_at=clock_timestamp() WHERE id=%s
        ''', (Jsonb(result), job['id']))
        return True


if __name__ == '__main__':
    from . import create_app
    application = create_app()
    while True:
        if not run_one(application):
            sleep(0.6)
