# Expediente Visual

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
