-- Esquema de producción en Supabase (proyecto compartido "portafolio-apis").
-- Cada API vive en su propio schema; este no se expone en la API REST de Supabase.
-- La app se conecta directo a Postgres con el rol postgres, así que RLS no la afecta.

create extension if not exists vector with schema extensions;

create schema if not exists finanzas_lucasia;
revoke all on schema finanzas_lucasia from anon, authenticated;

create table if not exists finanzas_lucasia.usuarios (
    id serial primary key,
    telefono_hash varchar(64) not null unique,
    creado timestamptz not null default now()
);

create table if not exists finanzas_lucasia.movimientos (
    id serial primary key,
    usuario_id integer not null references finanzas_lucasia.usuarios (id),
    mensaje_id varchar(128) not null unique,
    tipo varchar(10) not null,
    monto bigint not null,
    descripcion varchar(200) not null,
    categoria varchar(30) not null,
    fuente varchar(10) not null,
    fecha timestamptz not null default now()
);
create index if not exists ix_movimientos_usuario_id on finanzas_lucasia.movimientos (usuario_id);
create index if not exists ix_movimientos_fecha on finanzas_lucasia.movimientos (fecha);

create table if not exists finanzas_lucasia.mensajes_procesados (
    mensaje_id varchar(128) primary key,
    recibido timestamptz not null default now()
);

create table if not exists finanzas_lucasia.vectores (
    id serial primary key,
    coleccion varchar(64) not null,
    ref varchar(128) not null,
    texto text not null,
    metadatos json,
    embedding extensions.vector(384) not null
);
create index if not exists ix_vectores_coleccion on finanzas_lucasia.vectores (coleccion);
-- HNSW para búsqueda aproximada por distancia coseno.
create index if not exists ix_vectores_embedding on finanzas_lucasia.vectores
    using hnsw (embedding extensions.vector_cosine_ops);

-- Defensa adicional: RLS activo y sin políticas = nadie fuera de postgres/service_role lee nada.
alter table finanzas_lucasia.usuarios enable row level security;
alter table finanzas_lucasia.movimientos enable row level security;
alter table finanzas_lucasia.mensajes_procesados enable row level security;
alter table finanzas_lucasia.vectores enable row level security;
