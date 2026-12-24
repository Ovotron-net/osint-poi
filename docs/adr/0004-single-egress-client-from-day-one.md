# One egress client for all connector traffic, from Phase 1

The fail-closed Egress Proxy Gateway (TR-OPS-02) arrives in Phase 2, but every connector's outbound HTTP goes through a single SDK-provided egress client from the first connector onward; connectors never construct their own HTTP clients. When the gateway lands it plugs in behind that client, routing and kill switch included, without touching any connector. Rate limiting, circuit breaking (TR-ING-03) and secret injection (SEC-04) hang off the same choke point.
