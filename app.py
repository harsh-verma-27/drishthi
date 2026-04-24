import os
from flask import Flask, render_template, session, redirect, url_for
from flask_cors import CORS
from dotenv import load_dotenv
from models import db
from extensions import limiter, csrf

load_dotenv()

def create_app(test_config=None):
    app = Flask(__name__)
    _origins = os.getenv('CORS_ORIGINS', 'http://localhost:5000').split(',')
    CORS(app, origins=_origins)
    app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL')
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    secret = os.getenv('SECRET_KEY')
    if not secret:
        raise RuntimeError('SECRET_KEY environment variable is not set')
    app.config['SECRET_KEY'] = secret
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    app.config['RATELIMIT_STORAGE_URI'] = os.getenv('REDIS_URL')
    limiter.init_app(app)
    csrf.init_app(app)

    from routes.surveys import surveys_bp
    from routes.auth import auth_bp
    from routes.volunteer import volunteer_bp

    app.register_blueprint(surveys_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(volunteer_bp)

    # Exempt JSON API blueprints from CSRF protection.
    csrf.exempt(surveys_bp)
    csrf.exempt(volunteer_bp)

    @app.route('/')
    def landing():
        return render_template('landing.html', role=session.get('role'))

    @app.route('/ngo')
    def ngo_dashboard():
        if session.get('role') != 'ngo_admin':
            return redirect(url_for('auth.login'))
        return render_template('ngo_dashboard.html', GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'))

    @app.route('/volunteer')
    def volunteer():
        if session.get('role') != 'volunteer':
            return redirect(url_for('auth.login'))
        return render_template('volunteer_dashboard.html',
                               user_id=session.get('user_id'),
                               GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'))

    return app

app = create_app()

if __name__ == '__main__':
    app.run(debug=os.getenv('FLASK_DEBUG', 'false').lower() == 'true')