-- Local and CI only. Mimics the RDS master user, which can create roles and
-- owns the database but is not a superuser.
CREATE ROLE dbmaster LOGIN CREATEROLE PASSWORD 'local-master';
CREATE DATABASE conduit OWNER dbmaster;
