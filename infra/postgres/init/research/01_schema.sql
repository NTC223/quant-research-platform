CREATE SCHEMA IF NOT EXISTS research;
CREATE SCHEMA IF NOT EXISTS pool;
CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS community;
SET search_path TO research, pool, auth, community, public;

CREATE EXTENSION IF NOT EXISTS "pgcrypto"; 
