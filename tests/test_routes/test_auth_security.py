#SPDX-License-Identifier: MIT
import requests

from tests import server_port


def test_session_refresh_rejects_get():
    # Token endpoint must be POST-only; a GET used to be accepted, which let the
    # refresh token travel in the query string (and into the logs).
    response = requests.get(f'http://localhost:{server_port}/api/unstable/user/session/refresh')
    assert response.status_code == 405


def test_deauthorize_rejects_get():
    # Deauthorize must be POST-only so the session token is not sent in the URL.
    response = requests.get(
        f'http://localhost:{server_port}/account/application/deauthorize',
        allow_redirects=False,
    )
    assert response.status_code == 405
