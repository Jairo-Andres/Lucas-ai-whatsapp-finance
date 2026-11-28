# Plantilla de WhatsApp para el resumen semanal

WhatsApp solo permite texto libre dentro de las 24 h siguientes al último mensaje del usuario. Para enviar el resumen semanal a quien no ha escrito en ese plazo, se necesita una plantilla aprobada por Meta.

## Crearla

1. Entra a [WhatsApp Manager](https://business.facebook.com/wa/manage/message-templates/) → **Plantillas de mensajes** → **Crear plantilla**.
2. Elige la categoría **Utilidad**: es una actualización de la cuenta que el usuario pidió, no publicidad.
3. Ponle el nombre `resumen_semanal` y el idioma **Español** (`es`).
4. En el cuerpo escribe este texto, con las variables en este orden:

```
Hola 👋 Este es tu resumen de la semana del {{1}}: gastaste {{2}}. {{3}}
Escribe *panel* para ver el detalle con gráficas.
```

5. Meta pide un ejemplo de cada variable. Usa `17/11`, `$350.000` y `12% menos que la semana anterior.`
6. Envíala a revisión. Suele aprobarse en minutos u horas.

## Activarla

En Render, define `WHATSAPP_PLANTILLA_RESUMEN=resumen_semanal`. Desde ese momento, `POST /tareas/resumen-semanal` hace esto:

- **Dentro de la ventana de 24 h:** manda el resumen completo como texto libre (gratis).
- **Fuera de la ventana:** manda la plantilla, y la respuesta lo reporta en `con_plantilla`.

Las plantillas de utilidad tienen costo por mensaje según el país, y en Colombia es bajo. Si la variable está vacía, solo se escribe dentro de la ventana.

Las variables las arma `reportes.parametros_plantilla()`: fecha de inicio de la semana, total gastado y comparación con la semana anterior.
