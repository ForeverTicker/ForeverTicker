"""Tiny stand-in for FastAPI so the tests run where FastAPI isn't installed.
Routes are plain functions; tests call them directly."""
import sys
import types


class HTTPException(Exception):
    def __init__(self, status_code, detail=None, headers=None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FastAPI:
    def __init__(self, **kw):
        self.routes = {}

    def _reg(self, method, path):
        def deco(fn):
            self.routes[(method, path)] = fn
            return fn
        return deco

    def get(self, path, **kw):
        return self._reg("GET", path)

    def post(self, path, **kw):
        return self._reg("POST", path)

    def on_event(self, kind):
        return lambda fn: fn

    def middleware(self, kind):
        return lambda fn: fn

    def mount(self, *a, **k):
        pass


def Query(default=None, **kw):
    return default


def Header(default=None, **kw):
    return default


class Request:
    pass


class Response:
    def __init__(self, content=b"", status_code=200, headers=None, media_type=None):
        self.body = content.encode() if isinstance(content, str) else content
        self.status_code = status_code
        self.headers = dict(headers or {})
        self.media_type = media_type


class PlainTextResponse(Response):
    pass


class HTMLResponse(Response):
    pass


class JSONResponse(Response):
    def __init__(self, content=None, status_code=200, headers=None, **kw):
        import json
        super().__init__(json.dumps(content), status_code, headers, "application/json")
        self.content = content


class FileResponse(Response):
    def __init__(self, path, media_type=None, filename=None, **kw):
        super().__init__(b"", 200, None, media_type)
        self.path = path


class RedirectResponse(Response):
    def __init__(self, url, status_code=307, **kw):
        super().__init__(b"", status_code, {"location": url})


class StaticFiles:
    def __init__(self, *a, **k):
        pass


def install():
    fa = types.ModuleType("fastapi")
    fa.FastAPI, fa.HTTPException, fa.Query, fa.Header, fa.Request = FastAPI, HTTPException, Query, Header, Request
    resp = types.ModuleType("fastapi.responses")
    for c in (Response, PlainTextResponse, HTMLResponse, JSONResponse, FileResponse, RedirectResponse):
        setattr(resp, c.__name__, c)
    sf = types.ModuleType("fastapi.staticfiles")
    sf.StaticFiles = StaticFiles
    fa.responses, fa.staticfiles = resp, sf
    sys.modules.update({"fastapi": fa, "fastapi.responses": resp, "fastapi.staticfiles": sf})
