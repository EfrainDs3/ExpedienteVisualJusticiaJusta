# Expediente Visual

## Sistema privado con Docker

La versión con servidor usa Flask y PostgreSQL. Cada cuenta ve los expedientes que creó o que le compartieron. La demo estática de `dist/` se abre por separado.

### Iniciar en Windows

Desde PowerShell, en la raíz del proyecto, genera `.env` una sola vez. Conserva los valores para que la base existente siga funcionando.

```powershell
if (-not (Test-Path -LiteralPath '.env')) {
    @(
        ('POSTGRES_PASSWORD=' + (py -c "import secrets; print(secrets.token_hex(32))")),
        ('APP_DB_PASSWORD=' + (py -c "import secrets; print(secrets.token_hex(32))")),
        ('APP_SECRET=' + (py -c "import secrets; print(secrets.token_hex(32))")),
        'APP_PORT=8080',
        'APP_COOKIE_SECURE=0'
    ) | Set-Content -LiteralPath '.env' -Encoding Ascii
}
docker compose up -d --build
docker compose exec web flask --app sistema usuario crear operador
```

Abre `http://localhost:8080/` e ingresa con esa cuenta. Para crear otra cuenta repite el último comando con otro usuario. `usuario cambiar-clave operador` cambia la contraseña e invalida las sesiones de esa cuenta. Usa `.env.example` como referencia en otros entornos.

### Usar un expediente

1. En **Nuevo expediente**, selecciona el PDF inicial. El sistema propone número, título y un resumen documental a partir de las primeras páginas. Muestra también las referencias que encontró para cada etapa. Al guardar, llena los campos vacíos de la ficha judicial con los datos identificados en el PDF. Puedes editar la ficha y también crear el expediente manualmente.
2. En **Documentos PDF**, carga los originales. Cada carga admite hasta cuatro archivos, hasta 20 MiB por archivo y 64 MiB en total.
3. Al guardar un PDF, la cronología recibe borradores de las actuaciones cuya fecha y página se pudieron identificar. Abre cada borrador para comprobarlo con el original y confirmarlo, editarlo o descartarlo. En **Registrar actuación** puedes agregar otras fichas manualmente. El folio se registra por separado de la numeración del visor PDF.
4. Abre la actuación desde **Cronología** para consultar su ficha y las páginas vinculadas. El botón **Abrir original** permite consultar el PDF completo. Busca por los campos registrados o filtra por etapa.
5. En **Etapas del expediente**, consulta las páginas de referencia. El titular puede confirmar que el caso recorrió las cuatro etapas. Esa confirmación queda registrada por separado. En **Acceso**, el titular puede agregar o retirar a un editor que ya tenga cuenta. Un editor puede cargar PDFs y registrar o editar actuaciones de ese expediente.
6. El titular puede eliminar un expediente desde el icono de papelera en **Mis expedientes**. Al confirmar se eliminan también sus actuaciones y PDFs.
7. En **Editar ficha**, registra el juzgado, el juez, la fecha de formalización, la audiencia y su alcance. En **Guion de audiencia**, añade bloques de apertura, prueba documental o cierre. Cada bloque admite una idea breve para retomar la exposición y una referencia a un PDF del caso. **Leer** abre el bloque con controles de tamaño e impresión.

### Importar desde Google Drive

Para abrir un PDF desde el expediente sin configurar Google Cloud, en Drive usa **Compartir → Copiar enlace** y pégalo en **Vincular enlace de Google Drive**, disponible tanto al crear un expediente como en **Documentos PDF**. El sistema guarda el enlace. El archivo y sus permisos se mantienen en Drive, que abre el original cuando el usuario tiene acceso. Puedes seleccionar el enlace como fuente de una actuación o de un bloque de audiencia. La extracción automática requiere subir el PDF como archivo. [Permisos de Google Drive](https://support.google.com/drive/answer/7166529)

Con Google Cloud configurado, el botón **Desde Google Drive** aparece en **Nuevo expediente** y **Documentos PDF**. Al autorizar la selección, el navegador trae una copia de los PDFs que elegiste y el sistema la guarda en el expediente al pulsar **Crear expediente** o **Cargar PDFs**. Drive conserva sus archivos y la copia del expediente queda disponible para la audiencia. Las versiones posteriores se importan seleccionándolas de nuevo. El sistema usa el permiso por archivo `drive.file` y no guarda tokens de Google.

Para habilitarlo, configura un proyecto de Google Cloud del estudio. Habilita **Google Picker API** y **Google Drive API**, configura el consentimiento OAuth y crea un cliente OAuth de tipo **Aplicación web** y una clave de API para el navegador. En el cliente registra el origen exacto desde el que se abre el sistema, por ejemplo `http://localhost:8080` para la prueba local y el origen HTTPS del servidor para el cliente. Restringe la clave de API a Google Picker API y Google Drive API. En la restricción de sitios web, agrega la dirección del sistema con `/*` al final y `https://docs.google.com/*`, que aloja el selector. Si el proyecto está en modo de prueba, agrega los correos autorizados como usuarios de prueba. [Guía de Google Picker](https://developers.google.com/workspace/drive/picker/guides/web-picker)

Completa `GOOGLE_DRIVE_CLIENT_ID`, `GOOGLE_DRIVE_API_KEY` y `GOOGLE_DRIVE_PROJECT_NUMBER` en el `.env` existente y recrea la aplicación con `docker compose up -d --build --no-deps web`. Usa el **número** del proyecto de Google Cloud para el último valor. Esta integración usa el cliente web y no necesita su secreto OAuth.

Los metadatos y los binarios de los documentos se guardan en tablas separadas de PostgreSQL dentro del volumen `postgres_data`. El esquema de `sistema/schema.sql` se aplica al crear el volumen. La cuenta de la aplicación tiene permisos sobre las tablas y opera por separado de la cuenta administradora de PostgreSQL. Para generar y copiar una copia de respaldo que incluya los PDFs:

```powershell
docker compose exec -T db pg_dump -U expediente_admin -d expediente -Fc -f /tmp/expediente.dump
docker compose cp db:/tmp/expediente.dump ./expediente.dump
docker compose exec -T db rm -f /tmp/expediente.dump
```

Protege el archivo de respaldo igual que los expedientes. Para compartir el sistema por internet, despliega los contenedores en un servidor y configura HTTPS y `APP_COOKIE_SECURE=1`. La configuración de Compose de este proyecto escucha en la interfaz local. El autocompletado toma los datos de las primeras ocho páginas. La detección de etapas busca en el texto disponible de hasta 200 páginas y aplica OCR local a un máximo de ocho páginas con poco texto. La búsqueda de la cronología consulta el texto que se registra en las actuaciones.

Si actualizas una base existente, aplica las migraciones desde PowerShell y luego reconstruye la aplicación:

```powershell
Get-Content -Raw sistema/stages.sql | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U expediente_admin -d expediente
Get-Content -Raw sistema/hearing.sql | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U expediente_admin -d expediente
Get-Content -Raw sistema/activity_detection.sql | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U expediente_admin -d expediente
Get-Content -Raw sistema/drive_links.sql | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U expediente_admin -d expediente
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U expediente_admin -d expediente -c 'GRANT DELETE ON cases TO expediente;'
docker compose up -d --build web
```

## Demo estática

Primera versión de una guía navegable de expediente y preparación de audiencia. Se abre en el navegador sin instalar dependencias. El HTML carga los estilos desde el archivo local `styles.css`.

Es código propio en HTML, CSS y JavaScript. **No es una instalación ni una adaptación de TiddlyWiki.**

## Caso incluido

La muestra «Incidente en el almacén» es completamente ficticia. Contiene 16 actuaciones distribuidas en cuatro etapas y cinco bloques de audiencia. Las personas, las transcripciones, las fechas y los folios se inventaron para demostrar la navegación. No incluye un expediente real, archivos originales ni conclusiones jurídicas.

## Funciones

- Vista general y navegación por etapa: preliminar, preparatoria, intermedia y juicio oral.
- Cronología y listado de actuaciones, con filtros por etapa y tipo.
- Lectura de cada fuente en un panel, con resumen, texto, folios y enlaces a actuaciones relacionadas.
- Búsqueda de coincidencias de texto en todo el expediente, incluidos nombres y referencias.
- Guion de audiencia por bloques, preguntas de apoyo y fuentes vinculadas.
- Modo de audiencia, ajuste del tamaño de lectura y opción de imprimir la vista.
- Notas generales, notas por actuación, apuntes de audiencia y marcas de revisión.
- Registro manual de actuaciones y creación de un expediente vacío.
- Exportación del expediente a HTML o JSON, importación de copias JSON y descarga de una transcripción como TXT.

## Abrir y recorrer la muestra

1. Extrae el ZIP antes de trabajar con sus archivos.
2. Abre `dist/index.html` con un navegador moderno. Mantén `index.html` y `styles.css` en la misma carpeta.
3. Selecciona una etapa o entra a «Guion de audiencia».
4. Pulsa «Leer» o el título de una actuación para consultar la fuente. Los enlaces relacionados permiten continuar la lectura sin perder el bloque de audiencia.
5. Usa «Buscar en el expediente», o la tecla `/`, para localizar contenido. `Esc` cierra el panel o cuadro abierto.

## Registrar un caso propio

En «Gestionar expediente», elige «Comenzar un expediente vacío». Escribe un identificador único, un título y los datos iniciales. Después entra a una etapa o a «Actuaciones» y pulsa «Agregar actuación».

El registro manual solicita fecha, tipo, persona o entidad, folio, resumen y texto de la fuente. El contenido debe copiarse y revisarse manualmente. Añadir una actuación a la demostración la incorpora al caso ficticio; crea un expediente vacío para mantener separados los datos propios.

La interfaz permite añadir actuaciones, editar notas y modificar visualmente los cinco bloques del guion de audiencia: texto de intervención, preguntas y fuentes vinculadas. Otros campos estructurados, como el catálogo de personas y los vínculos entre actuaciones, se modifican mediante el JSON exportado o el código fuente.

## Importar y exportar

«Exportar» ofrece dos formatos:

- **HTML:** una copia navegable que incluye las actuaciones, el guion, las notas y las marcas de revisión actuales. Copia `styles.css` a la misma carpeta que el HTML. También puedes abrir el CSS desde el menú de exportación y usar «Guardar como» en el navegador.
- **JSON:** una copia estructurada para volver a importarla o editar sus datos.

Para recuperar una copia, abre «Gestionar expediente», elige «Importar una copia» y selecciona el JSON. Revisa la confirmación antes de sustituir el expediente abierto. Exporta el avance actual si necesitas conservar ambas versiones. La importación admite archivos de hasta 5 MB y comprueba fechas, identificadores y referencias entre actuaciones.

El JSON utiliza las secciones `case`, `stages`, `events`, `hearing`, `notes` y `reviewed`. Conserva los identificadores de etapa `preliminar`, `preparatoria`, `intermedia` y `juicio`; los vínculos de `relatedIds` y `eventIds` deben apuntar a actuaciones existentes.

## Guardado de notas

El guardado local depende del navegador y del lugar desde el que se abre el HTML. No sincroniza equipos, perfiles ni archivos descargados. Borrar los datos del navegador puede eliminar las notas guardadas allí.

**Exporta una copia después de cambios importantes y antes de trasladar el expediente a otro equipo.** Si el navegador bloquea el almacenamiento, conserva el trabajo mediante la exportación. Un HTML ya descargado no se actualiza automáticamente con cambios posteriores.

## Alcance de esta versión

La búsqueda funciona con los textos registrados. No extrae texto de PDF, no realiza OCR y no genera respuestas de inteligencia artificial. Tampoco integra visor de archivos originales, cuentas de usuario, permisos compartidos, servidor de datos ni edición simultánea entre personas.

La muestra no contiene vídeos, audios o PDF reales: las referencias a esos materiales forman parte de los textos ficticios. Para trabajar con un expediente real, deben sustituirse los datos de ejemplo y comprobarse las referencias a las fuentes.

## Editar el proyecto

Los archivos de `src/` separan la estructura (`shell.html`), los estilos (`style.css` y `overrides.css`) y el comportamiento (`app.js`). `build.py` genera `dist/index.html` con la lógica y los datos de ejemplo, y reúne los estilos en `dist/styles.css`.

Desde la carpeta del proyecto:

```bash
python3 build.py
```

En Windows, puede utilizarse `py build.py` si ese es el lanzador de Python instalado. Después de regenerar, abre `dist/index.html` para revisar el resultado. Los cambios realizados directamente en el HTML generado se perderán al volver a construirlo.

## Verificación

Se comprobó que los datos forman un JSON válido, contienen 16 actuaciones con reparto 4/4/3/5 entre las etapas, mantienen fechas ordenadas y no tienen identificadores duplicados ni vínculos a actuaciones inexistentes. También se verificaron los cinco bloques de audiencia y sus referencias. Estas comprobaciones corresponden a la integridad de los datos de muestra.

En navegador se probaron la búsqueda, las notas y su persistencia tras recargar, así como el registro de una actuación nueva.
También se comprobó la exportación de copias y la restauración del expediente mediante la importación de JSON.
Estas pruebas no constituyen una validación completa en dispositivos móviles.
