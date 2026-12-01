"""Baseline app_v0.py (chưa có bảo vệ) — điểm xuất phát của Thực hành 5.4."""

from flask import Flask, request

app = Flask(__name__)


@app.post("/items")
def create_item():
    body = request.get_json(silent=True) or {}
    return {"id": 42, "name": body.get("name", "demo")}, 201


if __name__ == "__main__":
    app.run(debug=True, port=5000)
