FROM caddy:2-alpine

# The Caddyfile is baked in rather than bind-mounted so the image is the unit of
# deployment (I-ADR-006: self-hosted and managed run identical images; every
# difference is configuration — here, the DOMAIN and ACME_EMAIL env vars).
COPY Caddyfile /etc/caddy/Caddyfile
