-- Fase 7: presupuestos mensuales por categoría.
create table if not exists finanzas.presupuestos (
    id serial primary key,
    usuario_id integer not null references finanzas.usuarios(id) on delete cascade,
    categoria varchar(30) not null,
    monto bigint not null check (monto > 0),
    unique (usuario_id, categoria)
);
create index if not exists ix_presupuestos_usuario_id on finanzas.presupuestos (usuario_id);
alter table finanzas.presupuestos enable row level security;
