"""Regression checks: docker compose exec -T web python -m unittest sistema.test_pdf"""

from datetime import datetime
from email.message import Message
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from unittest import TestCase
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row
from pypdf import PdfWriter
from werkzeug.datastructures import FileStorage

from . import create_app, intake, pdf_jobs
from .activity_detection import find_activities
from .sheet_detection import hearing_fields, schedule_review


REFERENCE = '00832-2022-20-2208-JR-PE-01'
NOTICE = 'Se señala audiencia para el 04/02/2027 a las 09:30 en Sala N° 3.'
COMPLAINTS = ['Denuncia verbal Nro. 11 de fecha 04/02/2027.', 'Denuncia verbal Nro. 12 de fecha 04/02/2027.']


class DetectionTests(TestCase):
    def test_same_day_reschedule(self):
        change = 'Se reprograma la audiencia del 04/02/2027 al 04/02/2027 a las 15:30 en Sala 5.'
        self.assertEqual(hearing_fields([NOTICE, change]), (datetime(2027, 2, 4, 15, 30), 'Sala 5'))

    def test_incomplete_and_conflicting_rooms(self):
        incomplete = NOTICE.split(' en Sala')[0] + '.'
        self.assertEqual(hearing_fields([incomplete, NOTICE]), hearing_fields([NOTICE]))
        self.assertEqual(hearing_fields([NOTICE, NOTICE.replace('N° 3', 'N° 4')]), (datetime(2027, 2, 4, 9, 30), ''))

    def test_same_day_proposals_across_documents(self):
        current = datetime(2027, 2, 4, 9, 30)
        def notice(room):
            change = {'from': '2027-02-04', 'at': '2027-02-04T15:30:00', 'room': room}
            return {'filename': 'aviso.pdf', 'stage_analysis': {'_coverage': {'changes': [change]}}}
        docs = [notice(''), notice('Sala 5')]
        _, proposals, warnings = schedule_review(current, docs)
        self.assertFalse(warnings)
        self.assertEqual(proposals, [(docs[1], datetime(2027, 2, 4, 15, 30), 'Sala 5')])
        _, proposals, warnings = schedule_review(current, docs + [notice('Sala 6')])
        self.assertFalse(proposals)
        self.assertTrue(warnings)

    def test_cancelled_hearings_and_filed_complaint(self):
        for text in ('Se canceló la audiencia de juicio oral del 12/03/2025.',
                     'No se ha llevado a cabo la audiencia de control de acusación del 12/03/2025.'):
            self.assertFalse(find_activities([text]))
        drafts = find_activities(['Se presentó denuncia verbal el 12/03/2025.'])
        self.assertEqual([d['date'] for d in drafts], ['2025-03-12'])

    def test_cancellation_belongs_to_a_specific_hour(self):
        for cancellation in ['Se cancela la audiencia del 04/02/2027 a las 17:00.',
                             'La audiencia del 04/02/2027 a las 17:00 queda suspendida.']:
            self.assertEqual(hearing_fields([NOTICE, cancellation]), (datetime(2027, 2, 4, 9, 30), 'Sala 3'))
            self.assertIsNone(hearing_fields([NOTICE, cancellation.replace('17:00', '09:30')])[0])

    def test_foreign_reference_breaks_inside_components(self):
        for split in ['00832-2022-20-\n9999-JR-PE-04', '99999-\n2026-10-1234-JR-PE-03']:
            report = intake.analyze_pages(['EXPEDIENTE: ' + REFERENCE,
                'EXPEDIENTE: ' + split + '\nJUEZ: ANA EJEMPLO\n' + NOTICE], '')
            self.assertEqual(report.excluded, [2])
            self.assertFalse(report.sheet['judge'])

    def test_court_prefix_header(self):
        pages = ['EXPEDIENTE: ' + REFERENCE,
                 'CORTE SUPERIOR DE JUSTICIA - EXPEDIENTE: 99999-2026-10-1234-JR-PE-03\n' + NOTICE,
                 'JUZGADO PENAL – EXPEDIENTE: ' + REFERENCE + '\n' + COMPLAINTS[0]]
        report = intake.analyze_pages(pages, '')
        self.assertEqual(report.excluded, [2])
        self.assertIsNone(report.sheet['hearing_at'])
        self.assertEqual(report.drafts[0]['page'], 3)

    def test_same_day_different_complainants(self):
        for example in ['{} presentó denuncia verbal de fecha 04/02/2027.',
                        'Denuncia verbal de fecha 04/02/2027. Denunciante: {}.']:
            pages = [example.format(person) for person in ('Ana', 'José', 'Ana')]
            self.assertEqual([d['page'] for d in find_activities(pages)], [1, 2])

    def test_split_verdict(self):
        drafts = find_activities(['SENTENCIA ABSOLUTORIA', 'Resolución número 7 del 04/03/2026. Se resuelve absolver al acusado.'])
        self.assertEqual([(d['code'], d['page']) for d in drafts], [('sentencia', 2)])

    def test_hearing_followed_by_suspended_penalty(self):
        text = 'Se realizó la audiencia de juicio oral del 15/04/2025. Se impuso pena suspendida.'
        self.assertEqual(find_activities([text])[0]['code'], 'juicio_oral')

    def test_cancelled_minutes_are_not_completed(self):
        text = 'Acta de audiencia de juicio oral del 15/04/2025. Se cancela la audiencia.'
        self.assertFalse(find_activities([text]))

    def test_excluded_platform(self):
        text = 'Se señala audiencia para el 04/02/2027 a las 09:30 y no se realizará por Zoom, sino de manera presencial.'
        self.assertEqual(hearing_fields([text])[1], 'Presencial')

    def test_header_with_separate_number_prefix(self):
        for prefix in ('N°', 'N.º', 'Nro.', 'Número'):
            page = f'EXPEDIENTE:\n{prefix} 99999-2026-10-1234-JR-PE-03\nJUEZ: ANA EJEMPLO\n{NOTICE}'
            report = intake.analyze_pages(['EXPEDIENTE: ' + REFERENCE, page], '')
            self.assertEqual(report.excluded, [2])
            self.assertFalse(report.sheet['judge'])
            self.assertIsNone(report.sheet['hearing_at'])

    def test_verdict_belongs_to_its_own_resolution(self):
        page = ('Resolución número 3 del 03/02/2026. Se dispone iniciar el juicio oral.\n'
                'SENTENCIA\nResolución número 5 del 04/03/2026. Vistos y oídos en juicio oral.')
        self.assertEqual([d['date'] for d in find_activities([page]) if d['code'] == 'sentencia'], ['2026-03-04'])

    def test_suspended_sentence_is_still_a_verdict(self):
        page = ('SENTENCIA\nResolución número 5 del 04/03/2026. Vistos y oídos en juicio oral. '
                'Se impone pena privativa de libertad suspendida.')
        self.assertEqual([d['code'] for d in find_activities([page])], ['sentencia'])

    def test_replacement_with_al(self):
        change = 'Se reprograma la audiencia del 04/02/2027 a las 09:30 al 05/03/2027 a las 10:15 en Sala 5.'
        self.assertEqual(hearing_fields([NOTICE, change]), (datetime(2027, 3, 5, 10, 15), 'Sala 5'))

    def test_suspension_with_date_before_verb(self):
        text = 'La audiencia del 04/02/2027 queda suspendida.'
        self.assertEqual(hearing_fields([NOTICE, text]), (None, ''))
        self.assertEqual(hearing_fields([NOTICE, text.replace('04/02', '05/02')])[1], 'Sala 3')

    def test_negated_order_and_control(self):
        for text in ['No se emitió auto de enjuiciamiento de fecha 12/04/2025.',
                     'No se realizó la audiencia de control de acusación.']:
            report = intake.analyze_pages([text], '')
            self.assertNotIn('intermedia', report.stages)
            self.assertFalse(report.drafts)

    def test_exact_citation_repeated_across_pages(self):
        text = 'Denuncia verbal de fecha 04/02/2027'
        drafts = find_activities([text + ' por hurto.', text + ' por hurto.', text + ' por lesiones.'])
        self.assertEqual([d['page'] for d in drafts], [1, 3])

    def test_time_continues_on_next_page(self):
        pages = ['Se señala audiencia para el 04/02/2027', 'a las 09:30 en Sala 3.']
        self.assertEqual(hearing_fields(pages), (datetime(2027, 2, 4, 9, 30), 'Sala 3'))
        self.assertEqual(hearing_fields([pages[0], 'Sello de recepción a las 09:30']), (None, ''))

    def test_whole_hours_require_period(self):
        for clock, hour in [('9 a. m.', 9), ('9 p.m.', 21), ('12 am', 0)]:
            self.assertEqual(hearing_fields([NOTICE.replace('09:30', clock)])[0], datetime(2027, 2, 4, hour))
        self.assertIsNone(hearing_fields([NOTICE.replace('09:30', '9')])[0])

    def test_split_and_multiple_headers(self):
        other = '99999-2026-10-1234-JR-PE-03'
        for header in ['EXPEDIENTE N°\n' + other, f'EXPEDIENTE: {REFERENCE} EXPEDIENTE: {other}']:
            report = intake.analyze_pages(['EXPEDIENTE N°\n' + REFERENCE, header + '\nJUEZ: ANA EJEMPLO\n' + NOTICE], '')
            self.assertEqual(report.reference, REFERENCE)
            self.assertEqual(report.excluded, [2])
            self.assertFalse(report.sheet['judge'])
            self.assertIsNone(report.sheet['hearing_at'])

    def test_replacement_uses_destination(self):
        text = 'Se reprograma la audiencia del 04/02/2027 para el 05/03/2027 a las 10:15 en Sala 5.'
        self.assertEqual(hearing_fields([NOTICE, text]), (datetime(2027, 3, 5, 10, 15), 'Sala 5'))

    def test_control_not_held(self):
        report = intake.analyze_pages(['No se realizó el control de acusación.'], '')
        self.assertNotIn('intermedia', report.stages)
        self.assertEqual(report.drafts, [])

    def test_unrelated_or_negated_cancellation(self):
        for text in ['Se deja sin efecto la multa.', 'No se suspende la audiencia.',
                     'Se cancela la audiencia del 01/01/2026.']:
            self.assertEqual(hearing_fields([NOTICE + ' ' + text]), (datetime(2027, 2, 4, 9, 30), 'Sala 3'))

    def test_multiple_reschedules(self):
        pages = ['Se reprograma la audiencia para el 05/03/2027 a las 10:15 en Sala 5.',
                 'Se reprograma la audiencia para el 06/03/2027 a las 11:15 en Sala 6.']
        self.assertEqual(hearing_fields(pages), (datetime(2027, 3, 6, 11, 15), 'Sala 6'))

    def test_compact_period(self):
        for clock, hour in [('03:30pm', 15), ('12:30am', 0), ('12:30PM', 12)]:
            self.assertEqual(hearing_fields([NOTICE.replace('09:30', clock)])[0], datetime(2027, 2, 4, hour, 30))

    def test_mixed_pdf_excludes_foreign_annex_and_keeps_original_page_numbers(self):
        pages = [f'EXPEDIENTE: {REFERENCE}', 'EXPEDIENTE: 99999-2026-10-1234-JR-PE-03\nJUEZ: ANA EJEMPLO\n' + NOTICE,
                 'DELITO: OTRO CASO\n' + COMPLAINTS[0], f'EXPEDIENTE: {REFERENCE}\n' + COMPLAINTS[1]]
        report = intake.analyze_pages(pages, '')
        self.assertEqual(report.excluded, [2, 3])
        self.assertFalse(report.sheet['judge'])
        self.assertIsNone(report.sheet['hearing_at'])
        self.assertEqual([item['page'] for item in report.drafts], [4])
        with patch.object(intake, 'pdf_text', return_value=(pages, False, '')):
            preview = intake.suggest_case('prueba.pdf', b'pdf', 4)
        self.assertNotIn('Otro caso', preview['title'])
        self.assertIn('2–3', preview['warning'])

    def test_cancelled_negated_and_rescheduled_hearings(self):
        for notice in ['No ' + NOTICE, NOTICE + ' Se deja sin efecto dicha audiencia.',
                       NOTICE + ' La audiencia queda suspendida.']:
            self.assertEqual(hearing_fields([notice]), (None, ''))
        replacement = 'Se reprograma la audiencia para el 05/03/2027 a las 10:15 en Sala 5.'
        self.assertEqual(hearing_fields([NOTICE, replacement]), (datetime(2027, 3, 5, 10, 15), 'Sala 5'))
        self.assertFalse(find_activities(['Acta de audiencia de juicio oral de fecha 12/06/2025. La audiencia fue suspendida.']))

    def test_notice_and_explicit_filing_dates(self):
        report = intake.analyze_pages([
            'Disposición fiscal N° 3 del 05/04/2022, notificada el 12/04/2022, que dispone la formalización de la investigación preparatoria.',
            'Denuncia verbal por hechos del 01/02/2022, presentada el día 15/02/2022.'], '')
        self.assertEqual(report.sheet['formalization_date'], '2022-04-05')
        self.assertEqual([d['date'] for d in report.drafts], ['2022-02-15', '2022-04-05'])

    def test_hearing_time_must_belong_to_notice(self):
        for suffix in ('. Sello de recepción: 16:52.', ' firmado a las 16:52', ' a las 08:93'):
            self.assertEqual(hearing_fields(['Se señala audiencia para el 04/02/2027' + suffix]), (None, ''))
        self.assertEqual(hearing_fields([NOTICE]), (datetime(2027, 2, 4, 9, 30), 'Sala 3'))
        written = 'Audiencia: cuatro de febrero de dos mil veintisiete a las 2:15 p. m. por Zoom.'
        self.assertEqual(hearing_fields([written]), (datetime(2027, 2, 4, 14, 15), 'Virtual (Zoom)'))
        self.assertEqual(hearing_fields([NOTICE, written]), (None, ''))

    def test_historical_location_is_not_a_scheduled_hearing(self):
        self.assertEqual(hearing_fields(['Audiencia pública realizada por Google Meet.']), (None, ''))

    def test_primary_header_and_normalized_reference(self):
        report = intake.analyze_pages(['Se cita 00001-2020-20-2208-JR-PE-01.',
                                       f'EXPEDIENTE: {REFERENCE}', 'Expediente: 00832-2022-0'], '')
        self.assertEqual(report.reference, REFERENCE)
        report.validate_reference('0832 – 2022 – 020 – 2208 – jr – pe – 01', 'a.pdf')
        report.validate_reference('00832-2022-20', 'a.pdf')
        with self.assertRaises(ValueError):
            report.validate_reference('00832-2022-20-2208-JR-PE-02', 'a.pdf')

    def test_distinct_acts_and_repeated_citations(self):
        for pages in (COMPLAINTS, [' '.join(COMPLAINTS)], COMPLAINTS + COMPLAINTS):
            self.assertEqual(len(find_activities(pages)), 2)
        self.assertEqual(len(find_activities(['Denuncia verbal del 04/02/2027.'] * 2)), 1)
        citations = ['Denuncia verbal N° 02-2018 del 31 de diciembre del 2018.',
                     'Denuncia verbal N.° 2-2018 (31/12/2018). Denuncia verbal del 31/12/2018.',
                     'Denuncia verbal Nro. 2 del 31/12/2018.']
        self.assertEqual(len(find_activities(citations)), 1)

    def test_dates_belong_to_their_own_act(self):
        pages = ['Denuncia verbal por hechos del 01/02/2022 presentada el 15/02/2022.',
                 'Disposición fiscal de fecha 03/01/2022: formalización de la investigación preparatoria. '
                 'Con fecha 08/08/2022 se dispuso la conclusión de la investigación preparatoria.']
        self.assertEqual([(a['code'], a['date']) for a in find_activities(pages)], [
            ('formalizacion', '2022-01-03'), ('denuncia', '2022-02-15'), ('conclusion', '2022-08-08')])
        self.assertFalse(find_activities(['Denuncia verbal por hechos del 01/02/2022.']))

    def test_negative_and_suspended_hearings(self):
        for text in ['No se realizó juicio oral.', 'Nunca se instaló la audiencia de juicio oral.']:
            report = intake.analyze_pages([text], '')
            self.assertNotIn('juicio', report.stages)
            self.assertEqual(report.drafts, [])
        text = 'Resolución número 5 del 04/03/2026. Vistos y oídos en juicio oral. Se dispone suspender la audiencia.'
        report = intake.analyze_pages([text], '')
        self.assertEqual([item['code'] for item in report.drafts], ['resolucion'])
        self.assertNotIn('Sentencia', report.stages['juicio']['label'])

    def test_hearings_charge_and_verdict(self):
        pages = ['Acta de audiencia de juicio oral de fecha 12/06/2025.',
                 'Con fecha 30 de octubre de 2024, el Ministerio Público formuló su requerimiento de acusación fiscal.',
                 'Acta de audiencia de control de acusación del 12/04/2025.',
                 'Sentencia absolutoria\nResolución número 6 del 15/06/2025.']
        self.assertEqual([draft['code'] for draft in find_activities(pages)],
                         ['acusacion', 'control', 'juicio_oral', 'sentencia'])

    def test_long_documents_and_ocr_failures(self):
        scanned = []
        def extract(tool, *args, timeout):
            if tool == 'pdftotext':
                count = int(args[3]) - int(args[1]) + 1
                Path(args[-1]).write_text('\f' * count)
            if tool == 'tesseract':
                scanned.append(args[1])
                Path(args[1] + '.txt').write_text('Denuncia verbal del 01/02/2022.')
                Path(args[1] + '.tsv').write_text('5\t1\t1\t1\t1\t1\t1\t1\t1\t1\t95\tDenuncia\n')
            return True

        with patch.object(intake, 'run_local', side_effect=extract):
            preview = intake.suggest_case('a.pdf', b'pdf', 205)
        self.assertEqual(preview['warning'], '')
        self.assertEqual(preview['draft_count'], 1)
        self.assertEqual(len(scanned), 205)
        def blurry(tool, *args, timeout):
            extract(tool, *args, timeout=timeout)
            if tool == 'tesseract':
                Path(args[1] + '.tsv').write_text('5\t1\t1\t1\t1\t1\t1\t1\t1\t1\t40\tDenuncia\n')
            return True
        with patch.object(intake, 'run_local', side_effect=blurry):
            preview = intake.suggest_case('a.pdf', b'pdf', 1)
        self.assertEqual(preview['confidence'], 'Baja')
        self.assertEqual(preview['draft_count'], 0)
        with patch.object(intake, 'run_local', return_value=False):
            self.assertIn('1–9', intake.analyze_pdf(b'pdf', 9).warning)


class PdfWorkflowTests(TestCase):
    """Exercise Flask and PostgreSQL using only connection-local temporary tables."""

    def setUp(self):
        self.db = psycopg.connect('', autocommit=True, row_factory=dict_row)
        self.addCleanup(self.db.close)
        self.db.execute('SET search_path TO pg_temp')
        for table in ('users', 'cases', 'case_members', 'documents', 'document_contents', 'activities', 'hearing_blocks'):
            self.db.execute(f'CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)')
        self.db.execute("INSERT INTO users (username, password_hash) VALUES ('tester', 'test')")
        self.db.execute("INSERT INTO cases (created_by, reference, title) VALUES (1, %s, 'Caso')", (REFERENCE,))
        self.db.execute("INSERT INTO case_members VALUES (1, 1, 'owner')")
        database = patch('sistema.db', return_value=self.db)
        database.start()
        self.addCleanup(database.stop)
        app = create_app()
        app.testing = True
        app.config['PDF_QUEUE'] = False
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session.update(user_id=1, version=1, csrf='test')
        stream = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(stream)
        self.content = stream.getvalue()

    def enable_queue(self):
        self.db.execute('CREATE TEMP TABLE pdf_jobs (LIKE public.pdf_jobs INCLUDING ALL)')
        database = patch.object(pdf_jobs, 'db', return_value=self.db)
        database.start()
        self.addCleanup(database.stop)
        self.client.application.config['PDF_QUEUE'] = True
        return lambda: pdf_jobs.run_one(self.client.application)

    def test_queue_drive_preview_and_creation(self):
        run = self.enable_queue()
        headers = {'Accept': 'application/json'}
        data = dict(csrf='test', drive_link='https://drive.google.com/file/d/sample/view')
        text = 'EXPEDIENTE: 00001-2019-20-2208-JR-PE-03\nSENTENCIA\n' + NOTICE
        with patch('sistema.download_drive_pdf') as download, patch.object(intake, 'pdf_text', return_value=([text], False, '')):
            download.side_effect = lambda *args: FileStorage(stream=BytesIO(self.content), filename='drive.pdf')
            queued = self.client.post('/expedientes/leer-pdf', data=data, headers=headers)
            self.assertEqual(queued.status_code, 202)
            download.assert_not_called()
            poll = queued.json['poll']
            self.assertEqual(self.client.get(poll, headers=headers).status_code, 202)
            self.assertTrue(run())
            preview = self.client.get(poll, headers=headers).json
            self.assertEqual(preview['confidence'], 'Alta')
            data.update({key: preview[key] for key in ('reference', 'title', 'summary', 'drive_digest')})
            poll = self.client.post('/expedientes/nuevo', data=data, headers=headers).json['poll']
            self.assertTrue(run())
            result = self.client.get(poll, headers=headers)
            self.assertEqual(result.status_code, 201)
            self.assertIn('Sala 3', self.client.get(result.json['location']).text)
            self.assertFalse(run())
            self.assertIsNone(self.db.execute('SELECT id FROM pdf_jobs WHERE payload IS NOT NULL OR parameters IS NOT NULL').fetchone())

    def test_queue_upload_and_reanalysis(self):
        run = self.enable_queue()
        with patch.object(intake, 'pdf_text', return_value=([COMPLAINTS[0]], False, '')):
            for url, extra in [('documentos', dict(documents=(BytesIO(self.content), 'a.pdf'))),
                               ('documentos/1/etapas', {})]:
                queued = self.client.post('/expedientes/1/' + url, data=dict(csrf='test', **extra))
                self.assertEqual(queued.status_code, 303)
                self.assertEqual(self.client.get(queued.location).status_code, 202)
                self.assertTrue(run())
                self.assertEqual(self.client.get(queued.location).status_code, 303)
        self.assertEqual(self.db.execute('SELECT count(*) FROM activities').fetchone()['count'], 1)

    def test_queue_rechecks_access(self):
        run = self.enable_queue()
        queued = self.client.post('/expedientes/1/documentos', data=dict(
            csrf='test', documents=(BytesIO(self.content), 'a.pdf')))
        self.db.execute('DELETE FROM pg_temp.case_members')
        self.assertTrue(run())
        self.assertEqual(self.client.get(queued.location).status_code, 404)
        self.assertIsNone(self.db.execute('SELECT id FROM documents').fetchone())
        self.assertEqual(self.db.execute("SELECT result->>'status' AS code FROM pdf_jobs").fetchone()['code'], '404')

    def test_repeat_manual_activity(self):
        url = '/expedientes/1/actuaciones/nueva'
        data = dict(csrf='test', title='Evento', stage='intermedia', kind='Prueba', event_date='2025-05-05')
        first = self.client.post(url, data=data)
        self.assertEqual(first.status_code, 303)
        self.assertEqual(first.location, self.client.post(url, data=data).location)
        self.client.post(url, data=dict(data, title='Otro'))
        self.assertEqual(self.db.execute('SELECT count(*) FROM activities').fetchone()['count'], 2)

    def test_missing_editor(self):
        result = self.client.post('/expedientes/1/acceso', data=dict(csrf='test', username='ausente', action='revoke'))
        self.assertIn('no tiene acceso como editor', result.text)

    def upload(self, text, warning=''):
        # Different simulated PDF texts need distinct bytes for duplicate detection.
        pdf = self.content + b'\n% ' + sha256(text.encode()).hexdigest().encode()
        with patch.object(intake, 'pdf_text', return_value=([text], False, warning)):
            return self.client.post('/expedientes/1/documentos', data={
                'csrf': 'test', 'documents': (BytesIO(pdf), 'prueba.pdf'),
            }, follow_redirects=True)

    def edit_sheet(self, reference=REFERENCE, **changes):
        url = '/expedientes/1/ficha'
        revision = re.search(r'name="revision" value="(\d+)"', self.client.get(url).text)[1]
        return self.client.post(url, data=dict(csrf='test', revision=revision, reference=reference, title='Caso', **changes))

    def retry(self, text):
        with patch.object(intake, 'pdf_text', return_value=([text], False, '')):
            self.assertEqual(self.client.post('/expedientes/1/documentos/1/etapas', data={'csrf': 'test'}).status_code, 303)

    def test_stale_deletion_confirmation(self):
        url = '/expedientes/1/eliminar'
        revision = re.search(r'name="revision" value="([^"]+)"', self.client.get(url).text)[1]
        self.assertIn(f'data-revision="{revision}"', self.client.get('/').text)
        self.assertEqual(self.edit_sheet('90000-2025-01-1234-JR-PE-01').status_code, 303)
        data = dict(csrf='test', confirmation='delete', revision=revision)
        self.assertEqual(self.client.post(url, data=data).status_code, 409)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_delete_rechecks_child_records(self):
        url = '/expedientes/1/eliminar'
        def revision():
            return re.search(r'name="revision" value="([^"]+)"', self.client.get(url).text)[1]
        data = dict(csrf='test', confirmation='delete', revision=revision())
        self.upload(COMPLAINTS[0])
        self.assertEqual(self.client.post(url, data=data).status_code, 409)
        data['revision'] = revision()
        self.assertEqual(self.client.post(url, data=data).status_code, 303)

    def test_cancelled_proposal_is_unavailable(self):
        self.upload(NOTICE)
        self.upload('Se reprograma la audiencia del 04/02/2027 al 05/03/2027 a las 10:15 en Sala 5.')
        self.upload('Se cancela la audiencia del 05/03/2027 a las 10:15.')
        page = self.client.get('/expedientes/1').text
        self.assertNotIn('Revisar nueva fecha', page)
        self.assertIn('figura cancelada', page)
        self.assertEqual(self.client.get('/expedientes/1/ficha?propuesta=2').status_code, 400)
        rev = self.db.execute('SELECT xmin::text AS revision FROM cases').fetchone()['revision']
        result = self.client.post('/expedientes/1/ficha?propuesta=2', data=dict(
            csrf='test', revision=rev, reference=REFERENCE, title='Caso', hearing_at='2027-03-05T10:15'))
        self.assertEqual(result.status_code, 400)

    def test_reschedule_chain(self):
        self.upload(NOTICE)
        self.upload('Se reprograma la audiencia del 05/03/2027 al 06/04/2027 a las 13:15 en Sala 6.')
        self.upload('Se reprograma la audiencia del 04/02/2027 al 05/03/2027 a las 10:15 en Sala 5.')
        page = self.client.get('/expedientes/1').text
        self.assertIn('06/04/2027 · 13:15 · Sala 6', page)
        self.assertNotIn('05/03/2027 · 10:15', page)
        self.assertIn('2027-04-06T13:15', self.client.get('/expedientes/1/ficha?propuesta=2').text)

    def test_discard_survives_ocr_offset(self):
        text = 'Denuncia verbal del 04/02/2027.'
        self.upload(text)
        self.db.execute("UPDATE activities SET pdf_state='discarded'")
        self.retry('Página 1. ' + text)
        self.assertEqual(self.db.execute('SELECT pdf_state FROM activities').fetchall(), [{'pdf_state': 'discarded'}])

    def test_old_position_key_survives_reanalysis(self):
        text = 'Denuncia verbal del 04/02/2027.'
        self.upload(text)
        suffix = sha256(b'p1-0').hexdigest()[:24]
        self.db.execute("UPDATE activities SET pdf_key=left(pdf_key,-24) || %s", (suffix,))
        self.retry('Página 1. ' + text)
        self.retry('Otra cabecera. ' + text)
        self.assertEqual(self.db.execute('SELECT count(*) FROM activities').fetchone()['count'], 1)

    def test_quarantine_foreign_activity_after_reanalysis(self):
        self.upload(COMPLAINTS[0])
        self.retry('Expediente: ' + REFERENCE + '\nExpediente: 99999-2026-10-1234-JR-PE-03\n' + COMPLAINTS[0])
        self.assertNotIn('Denuncia citada', self.client.get('/expedientes/1').text)
        self.assertEqual(self.client.get('/expedientes/1/actuaciones/1').status_code, 404)
        self.retry(COMPLAINTS[0])
        self.assertEqual(self.client.get('/expedientes/1/actuaciones/1').status_code, 200)

    def test_missing_hour_has_a_persistent_notice(self):
        self.upload(NOTICE)
        self.upload('Se reprograma la audiencia del 04/02/2027 para el 05/03/2027.')
        page = self.client.get('/expedientes/1').text
        self.assertIn('05/03/2027 sin hora válida', page)
        self.assertNotIn('Revisar nueva fecha', page)

    def test_manual_judge_and_court_clear(self):
        text = 'EXPEDIENTE: ' + REFERENCE + '\nJUEZ: ANA EJEMPLO\nJUZGADO: JUZGADO DE PRUEBA'
        self.upload(text)
        self.assertIn('Ana Ejemplo', self.client.get('/expedientes/1').text)
        self.assertEqual(self.edit_sheet().status_code, 303)
        self.retry(text)
        self.assertEqual(self.db.execute('SELECT judge,court FROM cases').fetchone(), {'judge': '', 'court': ''})

    def test_equivalent_references(self):
        for ref in ['0832-2022-020-2208-JR-PE-01', REFERENCE.replace('-', ' – '), REFERENCE.replace('-', ' - ')]:
            form = dict(csrf='test', reference=ref, title='Copia')
            self.assertEqual(self.client.post('/expedientes/nuevo', data=form).status_code, 400)

    def test_no_change_keeps_case_revision(self):
        self.upload(NOTICE)
        sql = 'SELECT xmin::text AS revision FROM cases'
        before = self.db.execute(sql).fetchone()
        self.retry(NOTICE)
        self.assertEqual(self.db.execute(sql).fetchone(), before)

    def test_lima_confirmation_date(self):
        self.db.execute("UPDATE cases SET stages_confirmed_by=1, stages_confirmed_at='2026-04-03 22:30:00-05'")
        self.assertIn('titular el 03/04/2026', self.client.get('/expedientes/1').text)

    def test_stale_confirmation(self):
        url = '/expedientes/1/etapas'
        rev = re.search(r'name="revision" value="(\d+)"', self.client.get('/expedientes/1').text)[1]
        form = dict(csrf='test', confirmation='confirm', revision=rev)
        self.assertEqual(self.client.post(url, data=form).status_code, 303)
        first = self.db.execute('SELECT stages_confirmed_at FROM cases').fetchone()
        self.assertEqual(self.client.post(url, data=form).status_code, 409)
        self.assertEqual(self.db.execute('SELECT stages_confirmed_at FROM cases').fetchone(), first)

    def test_cannot_rename_linked_case(self):
        self.upload(COMPLAINTS[0])
        rev = self.db.execute('SELECT xmin::text AS revision FROM cases').fetchone()['revision']
        self.client.post('/expedientes/1/etapas', data={'csrf': 'test', 'confirmation': 'confirm', 'revision': rev})
        self.assertEqual(self.edit_sheet('99999-2026-10-1234-JR-PE-03').status_code, 400)
        self.assertEqual(self.db.execute('SELECT reference FROM cases').fetchone()['reference'], REFERENCE)

    def test_reference_case_insensitivity(self):
        form = dict(csrf='test', reference=REFERENCE.lower(), title='Repetido')
        self.assertEqual(self.client.post('/expedientes/nuevo', data=form).status_code, 400)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cases').fetchone()['count'], 1)

    def test_change_in_later_pdf_survives_reload(self):
        self.upload(NOTICE)
        self.upload('Se reprograma la audiencia del 04/02/2027 al 05/03/2027 a las 10:15 en Sala 5.')
        page = self.client.get('/expedientes/1').text
        self.assertIn('Reprogramación en prueba.pdf', page)
        self.assertIn('05/03/2027 · 10:15 · Sala 5', page)
        proposal = self.client.get('/expedientes/1/ficha?propuesta=2').text
        self.assertIn('value="2027-03-05T10:15"', proposal)
        self.assertIn('value="Sala 5"', proposal)
        self.assertEqual(self.edit_sheet(hearing_at='2027-03-05T10:15', hearing_location='Sala 5').status_code, 303)
        self.assertNotIn('Reprogramación en prueba.pdf', self.client.get('/expedientes/1').text)

    def test_current_draft_gets_corrected_date_once(self):
        self.upload(COMPLAINTS[0])
        corrected = COMPLAINTS[0].replace('04/02', '05/02')
        self.retry(corrected)
        self.retry(corrected)
        self.assertEqual(self.db.execute('SELECT event_date::text FROM activities').fetchall(), [{'event_date': '2027-02-05'}])
        self.db.execute("UPDATE activities SET manually_edited=true")
        self.retry(COMPLAINTS[0])
        self.assertEqual(self.db.execute('SELECT event_date::text FROM activities').fetchall(), [{'event_date': '2027-02-05'}])

    def test_cleared_dates_stay_empty(self):
        text = NOTICE + ' Disposición fiscal del 04/01/2027: formalización de la investigación preparatoria.'
        self.upload(text)
        self.assertIsNotNone(self.db.execute('SELECT formalization_date FROM cases').fetchone()['formalization_date'])
        self.assertEqual(self.edit_sheet().status_code, 303)
        self.retry(text)
        self.assertEqual(self.db.execute('SELECT hearing_at, formalization_date FROM cases').fetchone(),
                         {'hearing_at': None, 'formalization_date': None})

    def test_refresh_drive_resource_key_in_place(self):
        with patch('sistema.download_drive_pdf', side_effect=ValueError('Sin acceso')):
            self.client.post('/expedientes/1/documentos/drive', data=dict(
                csrf='test', drive_link='https://drive.google.com/file/d/sample/view'))
        with patch('sistema.download_drive_pdf', return_value=FileStorage(stream=BytesIO(self.content), filename='a.pdf')), \
                patch.object(intake, 'pdf_text', return_value=([COMPLAINTS[0]], False, '')):
            self.client.post('/expedientes/1/documentos/drive', data=dict(
                csrf='test', drive_link='https://drive.google.com/file/d/sample/view?resourcekey=abc'))
        rows = self.db.execute('SELECT id, drive_url FROM documents').fetchall()
        self.assertEqual(rows, [{'id': 1, 'drive_url': 'https://drive.google.com/file/d/sample/view?resourcekey=abc'}])
        self.assertEqual(self.db.execute('SELECT count(*) FROM activities').fetchone()['count'], 1)

    def test_search_accents_and_dates(self):
        self.client.post('/expedientes/1/actuaciones/nueva', data=dict(csrf='test', stage='intermedia',
                         title='Acusación especial', event_date='2027-02-03', kind='Audiencia'))
        for term in ['acusacion', 'ACUSACIÓN', '03/02/2027', '2027-02-03']:
            self.assertIn('Acusación especial', self.client.get('/expedientes/1', query_string={'buscar': term}).text)

    def test_later_cancellation_flags_saved_hearing(self):
        self.upload(NOTICE)
        self.upload('Se deja sin efecto la audiencia del 04/02/2027 a las 09:30.')
        result = self.client.get('/expedientes/1')
        self.assertIn('Posible cancelación de audiencia en prueba.pdf', result.text)
        self.assertIn('Por verificar · 04/02/2027', result.text)
        self.db.execute("UPDATE cases SET hearing_at='2027-03-05 10:15'")
        self.assertNotIn('Posible cancelación', self.client.get('/expedientes/1').text)

    def test_undated_cancellation_is_not_applied_to_future_hearings(self):
        self.upload(NOTICE)
        text = 'Se suspende la audiencia.'
        self.assertIn('Por verificar · 04/02/2027', self.upload(text).text)
        self.db.execute("UPDATE cases SET hearing_at='2027-03-05 10:15'")
        with patch.object(intake, 'pdf_text', return_value=([text], False, '')):
            self.client.post('/expedientes/1/documentos/2/etapas', data={'csrf': 'test'})
        current = self.client.get('/expedientes/1').text
        self.assertIn('05/03/2027 · 10:15', current)
        self.assertNotIn('Posible cancelación de audiencia', current)

    def test_review_requires_current_draft(self):
        self.upload(COMPLAINTS[0])
        url = '/expedientes/1/actuaciones/1'
        def revision():
            return re.search(r'name="revision" value="(\d+)"', self.client.get(url).text)[1]
        old = revision()
        self.db.execute("UPDATE activities SET title='Nuevo texto' WHERE id=1")
        for decision in ['confirmed', 'discarded']:
            result = self.client.post(url + '/revision', data=dict(csrf='test', revision=old, decision=decision))
            self.assertEqual(result.status_code, 409)
            self.assertIn('El borrador cambió', result.text)
        current = dict(csrf='test', revision=revision(), decision='confirmed')
        self.assertEqual(self.client.post(url + '/revision', data=current).status_code, 303)
        self.assertEqual(self.db.execute('SELECT pdf_state FROM activities').fetchone()['pdf_state'], 'confirmed')

    def link_drive(self, key):
        with patch('sistema.download_drive_pdf', return_value=FileStorage(stream=BytesIO(self.content), filename='a.pdf')), \
                patch.object(intake, 'pdf_text', return_value=([NOTICE], False, '')):
            return self.client.post('/expedientes/1/documentos/drive', data={
                'csrf': 'test', 'drive_link': f'https://drive.google.com/file/d/{key}/view'}, follow_redirects=True)

    def test_drive_page_range(self):
        self.link_drive('sample')
        form = dict(csrf='test', stage='preliminar', event_date='2026-01-02', title='Nota', kind='Prueba', document_id='1')
        for page, status in [('99', 400), ('1', 303)]:
            result = self.client.post('/expedientes/1/actuaciones/nueva', data=dict(form, page_from=page))
            self.assertEqual(result.status_code, status)

    def test_duplicates_across_sources(self):
        self.link_drive('sample')
        self.assertIn('ya está registrado', self.link_drive('another').text)
        with patch.object(intake, 'pdf_text', return_value=([NOTICE], False, '')):
            response = self.client.post('/expedientes/1/documentos', data={
                'csrf': 'test', 'documents': (BytesIO(self.content), 'a.pdf')}, follow_redirects=True)
        self.assertIn('duplicados omitidos: 1', response.text)
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()['count'], 1)

    def test_create_with_same_file_and_link(self):
        with patch('sistema.download_drive_pdf', return_value=FileStorage(stream=BytesIO(self.content), filename='a.pdf')), \
                patch.object(intake, 'pdf_text', return_value=([NOTICE], False, '')):
            result = self.client.post('/expedientes/nuevo', data={
                'csrf': 'test', 'reference': 'prueba', 'title': 'Caso nuevo',
                'document': (BytesIO(self.content), 'a.pdf'), 'drive_link': 'https://drive.google.com/file/d/sample/view'},
                follow_redirects=True)
        self.assertIn('Se guardó una sola copia', result.text)
        self.assertEqual(self.db.execute('SELECT drive_url FROM documents').fetchall(), [{'drive_url': None}])

    def test_drive_duplicate_after_local_upload(self):
        with patch.object(intake, 'pdf_text', return_value=([NOTICE], False, '')):
            self.client.post('/expedientes/1/documentos', data={
                'csrf': 'test', 'documents': (BytesIO(self.content), 'a.pdf')})
        self.assertIn('ya está registrado', self.link_drive('same').text)
        self.db.execute('UPDATE documents SET stage_analysis=NULL')
        self.assertIn('ya está registrado', self.link_drive('legacy').text)
        self.assertEqual(self.db.execute('SELECT count(*) FROM documents').fetchone()['count'], 1)

    def test_stale_edits_keep_new_values(self):
        self.upload(COMPLAINTS[0])
        self.db.execute("INSERT INTO hearing_blocks (case_id, section, title, script) VALUES (1,'apertura','Inicio','Guion')")
        for path, data in [
            ('ficha', dict(reference=REFERENCE, hearing_at='2027-03-11T10:30', hearing_location='Sala 12')),
            ('actuaciones/1/editar', dict(stage='preliminar', event_date='2022-04-05', kind='Denuncia')),
            ('audiencia/1/editar', dict(section='apertura', position='1', script='Texto')),
        ]:
            url = '/expedientes/1/' + path
            revision = re.search(r'name="revision" value="(\d+)"', self.client.get(url).text)[1]
            data.update(revision=revision, csrf='test', title='Primera edición')
            self.assertEqual(self.client.post(url, data=data).status_code, 303)
            data.update(title='Otra edición', hearing_at='', hearing_location='')
            conflict = self.client.post(url, data=data)
            self.assertEqual(conflict.status_code, 409)
            self.assertIn('Otra edición', conflict.text)
            self.assertIn('Abrir la versión actual', conflict.text)
            self.assertIn('Primera edición', self.client.get(url).text)
        self.assertEqual(self.db.execute('SELECT hearing_location FROM cases').fetchone()['hearing_location'], 'Sala 12')

    def test_revocation_during_ocr_prevents_save(self):
        self.db.execute("UPDATE case_members SET role='editor'")
        def revoke(*args):
            self.db.execute('DELETE FROM pg_temp.case_members')
            return [NOTICE], False, ''

        with patch.object(intake, 'pdf_text', side_effect=revoke):
            result = self.client.post('/expedientes/1/documentos', data={
                'csrf': 'test', 'documents': (BytesIO(self.content), 'anexo.pdf')})
        self.assertEqual(result.status_code, 404)
        self.assertIsNone(self.db.execute('SELECT id FROM documents').fetchone())

    def test_partial_reanalysis_keeps_stage_evidence(self):
        self.upload(COMPLAINTS[0])
        with patch.object(intake, 'pdf_text', return_value=([''], False, 'Lectura incompleta')):
            response = self.client.post('/expedientes/1/documentos/1/etapas', data={'csrf': 'test'}, follow_redirects=True)
        self.assertIn('lectura anterior', response.text)
        self.assertIn('Denuncia identificada', response.text)

    def test_identical_pdfs_are_stored_once(self):
        self.upload(COMPLAINTS[0])
        response = self.upload(COMPLAINTS[0])
        self.assertIn('duplicados omitidos', response.text)
        self.assertEqual(self.db.execute('SELECT count(*) FROM document_contents').fetchone()['count'], 1)

    def test_related_annex_needs_review_and_never_fills_sheet(self):
        annex = '00832-2022-0-2208-JR-PE-01'
        pages = [f'EXPEDIENTE: {REFERENCE}', f'EXPEDIENTE: {annex}\n{NOTICE}\n{COMPLAINTS[0]}']
        with patch.object(intake, 'pdf_text', return_value=(pages, False, '')):
            result = self.client.post('/expedientes/1/documentos', data={
                'csrf': 'test', 'documents': (BytesIO(self.content), 'anexo.pdf')}, follow_redirects=True)
            self.assertIn('Incluir como borradores', result.text)
            self.assertIsNone(self.db.execute('SELECT id FROM activities').fetchone())
            for _ in range(2):
                result = self.client.post('/expedientes/1/documentos/1/etapas', data={
                    'csrf': 'test', 'annex': annex}, follow_redirects=True)
            self.assertIn('Anexo procesado', result.text)
        rows = self.db.execute('SELECT page_from, pdf_state FROM activities').fetchall()
        self.assertEqual(rows, [{'page_from': 2, 'pdf_state': 'draft'}])
        self.assertIsNone(self.db.execute('SELECT hearing_at FROM cases').fetchone()['hearing_at'])

    @patch('sistema.download_drive_pdf', side_effect=ValueError('Revisa los permisos.'))
    def test_restricted_drive_link_can_be_analyzed_later(self, download):
        response = self.client.post('/expedientes/1/documentos/drive', data={
            'csrf': 'test', 'drive_link': 'https://drive.google.com/file/d/sample/view'}, follow_redirects=True)
        self.assertIn('Pendiente de análisis', response.text)
        self.assertIn('Revisa los permisos', response.text)
        self.assertIn('Analizar PDF', response.text)

    @patch('sistema.download_drive_pdf')
    def test_drive_link_on_existing_case_and_retry(self, download):
        download.side_effect = lambda *args: FileStorage(stream=BytesIO(self.content), filename='drive.pdf')
        with patch.object(intake, 'pdf_text', return_value=([NOTICE, COMPLAINTS[0]], False, '')):
            response = self.client.post('/expedientes/1/documentos/drive', data={
                'csrf': 'test', 'drive_link': 'https://drive.google.com/file/d/sample/view'}, follow_redirects=True)
            self.assertIn('Sala 3', response.text)
            self.assertIn('Analizar PDF', response.text)
            self.assertEqual(self.client.post('/expedientes/1/documentos/1/etapas', data={'csrf': 'test'}).status_code, 303)
        self.assertEqual(download.call_count, 2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM activities').fetchone()['count'], 1)
        self.assertIsNone(self.db.execute('SELECT document_id FROM document_contents').fetchone())

    @patch('sistema.drive_links.HTTPSConnection')
    def test_drive_link_preview_and_save(self, connect):
        response = connect.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.headers = Message()
        response.headers['Content-Type'] = 'application/pdf'
        response.headers['Content-Disposition'] = 'attachment; filename="caso.pdf"'
        response.length = None
        response.read1.side_effect = [self.content, b'', self.content, b'']
        text = 'EXPEDIENTE: 00001-2019-20-2208-JR-PE-03\nSENTENCIA\n' + NOTICE + '\n' + COMPLAINTS[0]
        data = {'csrf': 'test', 'drive_link': 'https://drive.google.com/file/d/sample/view?resourcekey=key'}
        with patch.object(intake, 'pdf_text', return_value=([text], False, '')):
            preview = self.client.post('/expedientes/leer-pdf', data=data).json
            self.assertEqual(preview['drive_title'], 'caso.pdf')
            self.assertEqual(preview['reference'], '00001-2019-20-2208-JR-PE-03')
            self.assertEqual(preview['title'], 'Sentencia')
            self.assertIn('Sentencia', preview['summary'])
            data.update({key: preview[key] for key in ('reference', 'title', 'summary', 'drive_digest')})
            result = self.client.post('/expedientes/nuevo', data=data, follow_redirects=True)
        self.assertIn('Sala 3', result.text)
        self.assertIn('Abrir en Drive', result.text)
        self.assertIn('resourcekey=key', connect.return_value.request.call_args.args[1])
        self.assertIsNone(self.db.execute('SELECT document_id FROM document_contents').fetchone())
        self.assertIsNotNone(self.db.execute('SELECT id FROM activities').fetchone())

    @patch('sistema.drive_links.HTTPSConnection')
    def test_private_drive_link_and_bad_domain(self, connect):
        data = {'csrf': 'test', 'drive_link': 'https://example.com/file/d/sample/view'}
        self.assertEqual(self.client.post('/expedientes/leer-pdf', data=data).status_code, 400)
        connect.assert_not_called()
        data['drive_link'] = 'https://drive.google.com/open?id=sample'
        connect.return_value.getresponse.return_value.__enter__.return_value.status = 302
        result = self.client.post('/expedientes/leer-pdf', data=data)
        self.assertIn('permisos', result.json['error'])

    def test_mismatch_blocks_upload_and_reanalysis(self):
        foreign = 'EXPEDIENTE: 99999-2026-10-1234-JR-PE-03\n' + NOTICE
        response = self.upload(foreign)
        self.assertIn('Se canceló la operación', response.text)
        self.assertIsNone(self.db.execute('SELECT id FROM documents').fetchone())
        self.upload('EXPEDIENTE: ' + REFERENCE)
        with patch.object(intake, 'pdf_text', return_value=([foreign], False, '')):
            response = self.client.post('/expedientes/1/documentos/1/etapas', data={'csrf': 'test'}, follow_redirects=True)
        self.assertIn('Se canceló la operación', response.text)
        self.assertIsNone(self.db.execute('SELECT hearing_at FROM cases').fetchone()['hearing_at'])

    def test_mismatched_create_and_mixed_batch_are_atomic(self):
        foreign = (['EXPEDIENTE: 99999-2026-10-1234-JR-PE-03'], False, '')
        with patch.object(intake, 'pdf_text', return_value=foreign):
            response = self.client.post('/expedientes/nuevo', headers={'Accept': 'application/json'}, data={
                'csrf': 'test', 'document': (BytesIO(self.content), 'otro.pdf'),
                'title': 'Prueba', 'reference': '00111-2022-10-2208-JR-PE-01',
            })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cases').fetchone()['count'], 1)
        correct = ([f'EXPEDIENTE: {REFERENCE}\n{NOTICE}'], False, '')
        with patch.object(intake, 'pdf_text', side_effect=[correct, foreign]):
            response = self.client.post('/expedientes/1/documentos', data={
                'csrf': 'test', 'documents': [(BytesIO(self.content), name) for name in ('a.pdf', 'b.pdf')],
            }, follow_redirects=True)
        self.assertIn('Se canceló la operación', response.text)
        self.assertIsNone(self.db.execute('SELECT id FROM documents').fetchone())
        self.assertIsNone(self.db.execute('SELECT hearing_at FROM cases').fetchone()['hearing_at'])

    def test_next_hearing_cannot_supply_room_for_previous_date(self):
        self.upload('Audiencia: 04/02/2027 a las 09:30')
        self.upload('Audiencia: 05/02/2027 a las 11:00 en Sala 7')
        self.assertEqual(self.db.execute('SELECT hearing_location FROM cases').fetchone()['hearing_location'], '')
        self.upload(NOTICE)
        self.assertEqual(self.db.execute('SELECT hearing_location FROM cases').fetchone()['hearing_location'], 'Sala 3')

    def test_hearing_pair_and_coverage_survive_reload(self):
        self.upload('Audiencia pública realizada por Google Meet.')
        self.upload(NOTICE, 'Lectura incompleta en la página 1.')
        self.upload('Se programa audiencia para el 19/03/2027 a las 15:00 en Sala 5.')
        page = self.client.get('/expedientes/1')
        self.assertIn('04/02/2027 · 09:30', page.text)
        self.assertIn('Sala 3', page.text)
        self.assertIn('Análisis parcial', page.text)
        self.assertIn('Lectura incompleta en la página 1.', page.text)
        self.db.execute("UPDATE cases SET hearing_at=NULL, hearing_location='Google Meet'")
        self.upload(NOTICE)
        self.assertIsNone(self.db.execute('SELECT hearing_at FROM cases').fetchone()['hearing_at'])

    def test_reanalysis_preserves_legacy_decision_and_imports_second_record_once(self):
        self.upload(COMPLAINTS[0])
        stored = self.db.execute('SELECT content FROM document_contents').fetchone()['content']
        legacy_key = sha256(stored).hexdigest() + ':denuncia:2027-02-04'
        self.db.execute("UPDATE activities SET pdf_key=%s, pdf_state='discarded'", (legacy_key,))
        with patch.object(intake, 'pdf_text', return_value=([' '.join(COMPLAINTS)], False, '')):
            for _ in range(2):
                self.client.post('/expedientes/1/documentos/1/etapas', data={'csrf': 'test'})
        records = self.db.execute('SELECT pdf_state, title FROM activities ORDER BY id').fetchall()
        self.assertEqual([row['pdf_state'] for row in records], ['discarded', 'draft'])
        self.assertIn('12', records[1]['title'])

    def test_old_draft_date_is_corrected_once_with_evidence(self):
        text = 'Denuncia verbal por hechos del 01/02/2022 presentada el 15/02/2022.'
        self.upload(text)
        self.db.execute("""
            UPDATE activities SET event_date='2022-02-01', pdf_key=replace(pdf_key,'2022-02-15','2022-02-01'),
                excerpt='', summary='Detectada en prueba.pdf, página 1. Revisa la fecha y la etapa con el original.'
        """)
        with patch.object(intake, 'pdf_text', return_value=([text], False, '')):
            for _ in range(2):
                self.client.post('/expedientes/1/documentos/1/etapas', data={'csrf': 'test'})
        rows = self.db.execute('SELECT event_date, excerpt, summary FROM activities').fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['event_date'].isoformat(), '2022-02-15')
        self.assertEqual(rows[0]['excerpt'], text)
        self.assertIn('Confianza', rows[0]['summary'])

    def test_repeated_act_in_different_documents_is_flagged(self):
        self.upload(COMPLAINTS[0])
        self.content += b'\n% Second copy\n'
        response = self.upload(COMPLAINTS[0])
        self.assertEqual(response.text.count('Posible duplicado en otro PDF'), 2)
        self.db.execute("UPDATE activities SET pdf_state='discarded' WHERE id=1")
        self.assertNotIn('Posible duplicado', self.client.get('/expedientes/1').text)
