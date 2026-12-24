# Postgres + Apache AGE as the single datastore

Case metadata, audit data and the entity graph (TR-DAT-01) live in one PostgreSQL 16+ instance, with the graph in Apache AGE. One store is one thing to secure, encrypt with customer-managed keys (SEC-03), back up, ship into air-gapped installs, and purge per case for retention and crypto-shredding (SEC-06). Graph and relational writes for an observation can commit in one transaction.

## Considered Options

- **Neo4j**: more mature graph tooling, but a second datastore to operate, encrypt, and keep consistent with case metadata during purges.
