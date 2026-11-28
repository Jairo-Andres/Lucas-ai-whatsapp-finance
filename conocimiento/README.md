# Base de conocimiento del RAG

Cada archivo `.md` de esta carpeta se divide en fragmentos (uno por sección `##`) y se indexa con
`python -m app.ingesta`. El encabezado del archivo define la fuente que se cita en las respuestas:

```
---
fuente: Nombre visible de la fuente
url: https://enlace-a-la-fuente
---
```

Reglas para agregar documentos:
- Solo contenido propio o de fuentes públicas cuyo uso permita reproducirlo, siempre con su `url`.
- No copiar textos completos de terceros: resumir con palabras propias y enlazar el original.
- Datos que cambian cada año (topes, UVT, tasas) deben llevar el año y la fuente oficial.
