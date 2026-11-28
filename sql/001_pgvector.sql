-- Ejecutar una vez en Supabase (SQL Editor) antes de arrancar la API.
-- La API crea las tablas con SQLAlchemy; aquí solo se activa pgvector y se crea el índice.
create extension if not exists vector;

create table if not exists vectores (
    id serial primary key,
    coleccion varchar(64) not null,
    ref varchar(128) not null,
    texto text not null,
    metadatos json,
    embedding vector(384) not null
);
create index if not exists ix_vectores_coleccion on vectores (coleccion);
-- HNSW para búsqueda aproximada por distancia coseno.
create index if not exists ix_vectores_embedding on vectores using hnsw (embedding vector_cosine_ops);
