-- DEV ONLY: the API's database login for local development and CI.
-- Never run this against a real deployment: there, the login and its secret
-- come from the platform (Helm values / secrets manager, SEC-04).
--
-- Run after the migrations, which create the least-privilege group role
-- osint_app (SEC-05). The login holds no privileges of its own.
SET client_min_messages = warning;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'osint_api') THEN
        CREATE ROLE osint_api LOGIN PASSWORD 'osint-dev-api';
    END IF;
END $$;
GRANT osint_app TO osint_api;
