# Documentation

| Document                                                             | Read it to                                                                      |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| [Architecture](architecture.md)                                      | See how the parts connect, and what is built and what is planned                |
| [Security](security.md)                                              | Understand sign-in, permissions, the audit log, trust boundaries and known gaps |
| [API reference](api.md)                                              | Call the HTTP API                                                               |
| [Data model](data-model.md)                                          | See the tables, database roles and guarantees                                   |
| [Development](development.md)                                        | Set up, test and change the code                                                |
| [Operations](operations.md)                                          | Configure, monitor and troubleshoot a running system                            |
| [Decision records](adr/)                                             | Learn why each major technology was chosen                                      |
| [Technical specification](osint_platform_technical_specification.md) | Look up a requirement by its ID, such as `SEC-05`                               |

The specification says what the finished platform must do. The other documents describe the code as it is today, and mark anything planned as planned.

`backend/tests/test_docs.py` fails when an API route, a setting, a permission or a link in these documents no longer matches the code.
