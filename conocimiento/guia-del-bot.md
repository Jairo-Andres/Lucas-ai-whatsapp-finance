---
fuente: Guía del bot
url: https://github.com/Jairo-Andres/Lucas-ai-whatsapp-finance#uso
---

## Cómo registrar un gasto o un ingreso
Escribe el movimiento como se lo contarías a un amigo, con el monto en cualquier parte del mensaje: "almuerzo 18 mil", "pagué 45 lucas de taxi" o "me pagaron la quincena 1,2 millones". El bot detecta si es gasto o ingreso, le asigna una categoría y confirma lo que guardó. También funcionan los prefijos #gasto y #ingreso.

## Formatos de monto que entiende
Acepta números con o sin puntos de miles (45000, 45.000, $45.000), abreviaturas (45k, 1.5M) y expresiones colombianas: "mil", "lucas" (miles) y "palos" o "millones". Combina montos como "1 millón 200 mil". Si el monto tiene centavos, se descartan. Cuando un mensaje trae varios montos sueltos, solo registra el primero; para registrar varios, envía un mensaje por cada uno.

## Categorías disponibles
Las categorías son comida, transporte, hogar, salud, entretenimiento, educación, compras, salario y otros. Se asignan por palabras clave de la descripción (por ejemplo, "taxi" va a transporte y "arriendo" a hogar). Los ingresos solo usan salario u otros. Si una categoría queda mal, borra el registro con "deshacer" y vuelve a escribirlo con una descripción más clara.

## Cómo corregir o borrar un registro
Escribe "deshacer", "borra el último" o "me equivoqué" para eliminar el último movimiento que registraste. El bot responde con el monto y la descripción del movimiento borrado. Solo se puede deshacer el último registro de cada vez.

## Cómo consultar cuánto has gastado
Pregunta de forma natural: "¿cuánto gasté en comida esta semana?", "¿cuánto gasté hoy?" o "¿cuánto gané este mes?". Los periodos disponibles son hoy, ayer, esta semana, este mes y este año; si no indicas periodo, se usa el mes actual. Para ver ingresos, gastos y balance del mes por categoría, escribe "resumen".

## Cómo buscar un gasto puntual
Escribe "busca" seguido de lo que recuerdes, por ejemplo "busca la salida a cine" o "busca lo de la droguería". El bot compara el significado de tu búsqueda con las descripciones de tus movimientos y muestra los más parecidos con su fecha y monto.

## Privacidad de tus datos
El número de teléfono no se guarda en claro: se almacena un hash con sal que no permite recuperarlo. Cada usuario solo puede ver y consultar sus propios movimientos. Los mensajes se procesan para registrar movimientos y responder preguntas; el modelo de lenguaje solo recibe el texto del mensaje, nunca tu número.

## Por qué no se duplican los registros
WhatsApp puede reenviar el mismo mensaje si el servidor tarda en responder. Cada mensaje tiene un identificador único y el bot lo anota la primera vez que lo procesa, así que los reintentos se ignoran y ningún gasto queda registrado dos veces.

## Cómo usa la inteligencia artificial
Las reglas propias resuelven los casos claros. El modelo de lenguaje solo se consulta cuando las reglas no deciden, y su respuesta se valida: si propone un monto que no aparece en tu mensaje, se descarta. Las respuestas a preguntas se basan en esta guía y en los documentos indexados, y citan la fuente.
