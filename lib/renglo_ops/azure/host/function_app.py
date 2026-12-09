import azure.functions as func

# Indexed at import time. The API reads Entra settings from the environment,
# so the Flask app is created on the first request.
_wsgi = None


def _application(environ, start_response):
    global _wsgi
    if _wsgi is None:
        from renglo_api.application import app as flask_app

        _wsgi = flask_app
    return _wsgi(environ, start_response)


# Routes check the Entra bearer token. The Functions host key is not required.
app = func.WsgiFunctionApp(
    app=_application,
    http_auth_level=func.AuthLevel.ANONYMOUS,
)
