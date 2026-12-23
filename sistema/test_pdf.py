"""Regression checks: docker compose exec -T web python -m unittest sistema.test_pdf"""

from datetime import datetime
from email.message import Message
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row
from pypdf import PdfWriter

from . import create_app, intake
from .activity_detection import find_activities
from .sheet_detection import hearing_fields


REFERENCE = '00832-2022-20-2208-JR-PE-01'
NOTICE = 'Se señala audiencia para el 04/02/2027 a las 09:30 en Sala N° 3.'
COMPLAINTS = ['Denuncia verbal Nro. 11 de fecha 04/02/2027.', 'Denuncia verbal Nro. 12 de fecha 04/02/2027.']


class DetectionTests(TestCase):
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
        self.assertEqual(len(find_activities(['Denuncia verbal del 04/02/2027.'] * 2)), 2)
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
        def extract(tool, *args, timeout):
            if tool == 'pdftotext':
                count = int(args[3]) - int(args[1]) + 1
                Path(args[-1]).write_text('\f' * count)
            if tool == 'tesseract':
                Path(args[1] + '.txt').write_text('Denuncia verbal del 01/02/2022.')
            return True

        with patch.object(intake, 'run_local', side_effect=extract):
            preview = intake.suggest_case('a.pdf', b'pdf', 205)
        self.assertEqual(preview['warning'], '')
        self.assertEqual(preview['draft_count'], 205)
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
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session.update(user_id=1, version=1, csrf='test')
        stream = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(stream)
        self.content = stream.getvalue()

    def upload(self, text, warning=''):
        with patch.object(intake, 'pdf_text', return_value=([text], False, warning)):
            return self.client.post('/expedientes/1/documentos', data={
                'csrf': 'test', 'documents': (BytesIO(self.content), 'prueba.pdf'),
            }, follow_redirects=True)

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
        legacy_key = sha256(self.content).hexdigest() + ':denuncia:2027-02-04'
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
