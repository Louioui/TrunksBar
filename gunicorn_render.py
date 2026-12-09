"""Gunicorn settings for Render's managed HTTPS ingress only."""
import os

bind = f"0.0.0.0:{int(os.environ.get('PORT', '10000'))}"
workers = 1
threads = 4
timeout = 60
accesslog = '-'
errorlog = '-'
umask = 0o077

# Render terminates TLS before forwarding to this service. Do not use this
# configuration on a server directly reachable without its trusted ingress.
forwarded_allow_ips = '*'
secure_scheme_headers = {'X-FORWARDED-PROTO': 'https'}
