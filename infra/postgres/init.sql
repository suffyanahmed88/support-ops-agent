-- Login role used by the API and the worker.
--
-- It owns nothing and is neither a superuser nor BYPASSRLS, so row-level
-- security applies to every query it runs. Migrations run as the owner role and
-- grant this role only the table privileges it needs.
--
-- The password is for local development and CI only.
CREATE ROLE supportops_app LOGIN PASSWORD 'supportops-app-dev'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
