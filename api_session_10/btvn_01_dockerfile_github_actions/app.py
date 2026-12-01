"""BTVN Bài 1: Flask Tasks API chuẩn sẵn sàng đóng gói Docker & CI/CD GitHub Actions."""

import os
from flask import Flask, jsonify, request


def create_app() -> Flask:
    app = Flask(__name__)
    app_version = os.environ.get("APP_VERSION", "dev")

    tasks: dict[int, dict] = {
        1: {"id": 1, "title": "Viết multi-stage Dockerfile", "done": True},
        2: {"id": 2, "title": "Cấu hình GitHub Actions tag theo Git SHA", "done": True},
    }
    seq = {"next_id": 3}

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok", version=app_version), 200

    @app.get("/readyz")
    def readyz():
        return jsonify(status="ready", version=app_version), 200

    @app.get("/api/tasks")
    def list_tasks():
        return jsonify(tasks=list(tasks.values()), version=app_version), 200

    @app.post("/api/tasks")
    def create_task():
        body = request.get_json(silent=True)
        title = body.get("title") if isinstance(body, dict) else None
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
            return jsonify(error="title must be a string (1..120 chars)"), 400
        task_id = seq["next_id"]
        seq["next_id"] += 1
        task = {"id": task_id, "title": title.strip(), "done": False}
        tasks[task_id] = task
        return jsonify(task), 201

    @app.get("/api/tasks/<int:task_id>")
    def get_task(task_id: int):
        task = tasks.get(task_id)
        if task is None:
            return jsonify(error="task not found"), 404
        return jsonify(task), 200

    @app.patch("/api/tasks/<int:task_id>")
    def update_task(task_id: int):
        task = tasks.get(task_id)
        if task is None:
            return jsonify(error="task not found"), 404
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="invalid JSON body"), 400
        if "title" in body:
            title = body["title"]
            if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
                return jsonify(error="invalid title"), 400
            task["title"] = title.strip()
        if "done" in body:
            if not isinstance(body["done"], bool):
                return jsonify(error="done must be boolean"), 400
            task["done"] = body["done"]
        return jsonify(task), 200

    @app.delete("/api/tasks/<int:task_id>")
    def delete_task(task_id: int):
        if task_id not in tasks:
            return jsonify(error="task not found"), 404
        del tasks[task_id]
        return "", 204

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
