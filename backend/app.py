"""Flask application factory & entry point for DemandSense AI Inventory Optimizer."""
from pathlib import Path
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

from backend.config import Config
from backend.database import get_session, init_db, remove_session
from backend.routes.admin_routes import admin_bp
from backend.routes.auth_routes import auth_bp
from backend.routes.forecast_routes import forecast_bp
from backend.routes.po_routes import po_bp
from backend.routes.upload_routes import upload_bp
from backend.seed import seed_base_data


def create_app(test_config: dict | None = None) -> Flask:
    frontend_dir = Path(Config.BASE_DIR) / "frontend"
    app = Flask(__name__, static_folder=str(frontend_dir), static_url_path="")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    CORS(app, resources={r"/api/*": {"origins": "*"}})

    init_db(app.config["SQLALCHEMY_DATABASE_URI"])
    db = get_session()
    try:
        seed_base_data(db)
    finally:
        remove_session()

    @app.teardown_appcontext
    def _cleanup(_exc=None):
        remove_session()

    app.register_blueprint(auth_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(forecast_bp)
    app.register_blueprint(po_bp)
    app.register_blueprint(admin_bp)

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "service": "DemandSense AI Inventory Optimizer (UC-47)"}), 200

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    return app


if __name__ == "__main__":
    import os
    application = create_app()
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    application.run(host="127.0.0.1", port=5000, debug=debug_mode)
