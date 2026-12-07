"""Run a password-protected owner demo backed by its own SQLite database."""

import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from flask import Response, request, session

# Fail closed before importing the main app, which otherwise uses preview state.
demo_state = Path(os.environ['TRUNKS_STATE']).resolve()
if not (demo_state / '.owner-demo').is_file():
    raise SystemExit('Use a separate, initialized owner demo directory.')

from server import PUBLIC_URL, app

if not PUBLIC_URL:
    raise SystemExit('Set TRUNKS_PUBLIC_URL to the owner demo origin.')

viewer_password = (demo_state / 'viewer-password').read_text().strip().encode()
if len(viewer_password) < 8:
    raise SystemExit('Set a viewer password of at least eight characters.')

public_host = urlsplit(PUBLIC_URL).hostname
app.config.update(TRUSTED_HOSTS=[public_host, '127.0.0.1'], SESSION_COOKIE_SECURE=True,
                  SESSION_COOKIE_NAME='trunks_owner_demo', OWNER_DEMO=True)
app.jinja_env.globals['owner_demo'] = True

@app.before_request
def require_viewer_password():
    auth = request.authorization
    if (auth and auth.type == 'basic' and auth.username == 'trunks' and
            secrets.compare_digest((auth.password or '').encode(), viewer_password)):
        return None
    session.clear()
    return Response('Enter the Trunks preview credentials to continue.', 401,
                    headers={'WWW-Authenticate': 'Basic realm="Trunks Owner Preview", charset="UTF-8"'})

@app.after_request
def private_preview(response):
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    response.headers['Cache-Control'] = 'private, no-store'
    return response

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=4184)
