-- Fase 5: datos para mensajes proactivos (resumen semanal y alertas).
-- destino: ID de usuario por empresa (BSUID) que envía Meta; nunca el número de teléfono.
-- ultimo_mensaje: WhatsApp solo permite texto libre dentro de las 24 h siguientes.
alter table finanzas_lucasia.usuarios add column if not exists destino varchar(128);
alter table finanzas_lucasia.usuarios add column if not exists ultimo_mensaje timestamptz;
