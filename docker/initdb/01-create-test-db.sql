-- Runs once, when the data volume is first initialised.
-- Creates the database used by the backend test suite and enables
-- PostGIS in both databases (the Alembic migration also creates the
-- extension, so this is belt and braces for fresh volumes).
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE DATABASE civictrack_test;
\connect civictrack_test
CREATE EXTENSION IF NOT EXISTS postgis;
