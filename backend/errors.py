"""ข้อผิดพลาดของ API: ส่งกลับเป็น JSON {"error": "..."} เสมอ"""

from __future__ import annotations

from flask import jsonify, request
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def register_error_handlers(app):
    @app.errorhandler(ApiError)
    def _api_error(err):
        return jsonify(error=err.message), err.status

    @app.errorhandler(HTTPException)
    def _http_error(err):
        if request.path.startswith("/api/"):
            return jsonify(error=err.description or err.name), err.code
        return err
