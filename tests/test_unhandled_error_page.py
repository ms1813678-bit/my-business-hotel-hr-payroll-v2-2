"""Batch 47 A: an unforeseen error answers with the app's own page, never Starlette's bare English one."""
import pytest
from fastapi.testclient import TestClient

from app.main import app

BOOM_PATH = "/__batch47_boom"


@pytest.fixture()
def boom_route():
    """A route that raises, registered only for the length of one test."""
    def _boom():
        raise RuntimeError("secret sql detail")

    app.add_api_route(BOOM_PATH, _boom, methods=["GET"])
    try:
        yield
    finally:
        app.router.routes = [route for route in app.router.routes
                             if getattr(route, "path", "") != BOOM_PATH]


def _get(accept="text/html", language=None):
    # raise_server_exceptions=False: the point is the answer the browser gets, not the traceback pytest would re-raise.
    client = TestClient(app, raise_server_exceptions=False)
    cookies = {"my_hr_language": language} if language else None
    return client.get(BOOM_PATH, headers={"accept": accept}, cookies=cookies)


def test_unhandled_error_renders_the_app_page_in_arabic(boom_route):
    page = _get()
    assert page.status_code == 500
    assert "تعذر إكمال العملية." in page.text
    assert "ارجع وجرّب مرة أخرى." in page.text
    for leaked in ("secret sql detail", "RuntimeError", "Traceback"):
        assert leaked not in page.text


def test_unhandled_error_page_is_english_with_no_arabic(boom_route):
    page = _get(language="en")
    assert page.status_code == 500
    assert "Go back and try again." in page.text
    assert "تعذر إكمال العملية." not in page.text


def test_unhandled_error_answers_json_with_a_reference(boom_route):
    response = _get(accept="application/json")
    assert response.status_code == 500
    body = response.json()
    assert body["detail"] == "تعذر إكمال العملية."
    assert len(body["reference"]) == 12
    assert "secret sql detail" not in response.text
