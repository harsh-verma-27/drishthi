from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func
from geoalchemy2 import Geometry, Geography
from datetime import datetime, timezone

def _utcnow():
    return datetime.now(timezone.utc)
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


class Skill(db.Model):
    __tablename__ = 'skills'
    name  = db.Column(db.String(50),  primary_key=True)
    label = db.Column(db.String(100), nullable=False)

    def to_dict(self):
        return {"name": self.name, "label": self.label}

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.String(128), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    location = db.Column(Geometry(geometry_type='POINT', srid=4326, spatial_index=True), nullable=True)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    ngo_id = db.Column(db.String(100), nullable=True)
    skills = db.Column(JSONB, nullable=False, server_default='[]')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Survey(db.Model):
    __tablename__ = 'surveys'

    id = db.Column(db.Integer, primary_key=True)
    ngo_id = db.Column(db.String(100), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    objective = db.Column(db.Text, nullable=False)
    
    # Survey schematic defining structure and conditional logic.
    schema = db.Column(JSONB, nullable=False) 
    version = db.Column(db.Integer, default=1, nullable=False)

    target_lat = db.Column(db.Float, nullable=True)
    target_lng = db.Column(db.Float, nullable=True)
    allowed_radius_meters = db.Column(db.Integer, nullable=True)
    
    is_active = db.Column(db.Boolean, default=True)
    status = db.Column(db.String(20), default='pending')
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, server_default=db.func.now())
    last_analysis_text = db.Column(db.Text, nullable=True)
    last_analyzed_at = db.Column(db.DateTime, nullable=True)

    # One-to-many relationship mapping survey to its responses.
    responses = db.relationship('SurveyResponse', backref='survey', lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "ngo_id": self.ngo_id,
            "title": self.title,
            "objective": self.objective,
            "schema": self.schema,
            "version": self.version,
            "target_lat": self.target_lat,
            "target_lng": self.target_lng,
            "allowed_radius_meters": self.allowed_radius_meters,
            "is_active": self.is_active,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_analysis_text": self.last_analysis_text,
            "last_analyzed_at": self.last_analyzed_at.isoformat() if self.last_analyzed_at else None
        }

class SurveyResponse(db.Model):
    __tablename__ = 'survey_responses'

    id = db.Column(db.Integer, primary_key=True)
    survey_id = db.Column(db.Integer, db.ForeignKey('surveys.id'), nullable=False)
    volunteer_id = db.Column(db.String(100), db.ForeignKey('users.id'), nullable=False)
    
    # Geolocation coordinates recorded upon submission.
    location = db.Column(Geography(geometry_type='POINT', srid=4326), nullable=False)
    
    # JSON payload of survey answers.
    answers = db.Column(JSONB, nullable=False) 
    
    # Spatial index reference.
    hex_id = db.Column(db.String(15), nullable=True)
    
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), server_default=db.func.now())
    
    accuracy_meters = db.Column(db.Float, nullable=True)

    # Flag to exclude responses from analysis without deletion.
    is_flagged = db.Column(db.Boolean, default=False)

    def to_dict(self):
        from shapely import wkb
        point = wkb.loads(bytes(self.location.data))
        
        return {
            "id": self.id,
            "survey_id": self.survey_id,
            "volunteer_id": self.volunteer_id,
            "lat": point.y,
            "lng": point.x,
            "hex_id": self.hex_id,
            "answers": self.answers,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "is_flagged": self.is_flagged,
            "accuracy_meters": self.accuracy_meters
        }

class GridAnomaly(db.Model):
    __tablename__ = 'grid_anomalies'

    id = db.Column(db.Integer, primary_key=True)
    survey_id = db.Column(db.Integer, db.ForeignKey('surveys.id'), nullable=False)
    hex_id = db.Column(db.String(15), nullable=False, index=True)
    system_tag = db.Column(db.String(50), nullable=False)
    z_score = db.Column(db.Float, nullable=True)
    evidence_payload = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default='pending')
    hex_sitrep = db.Column(db.Text, nullable=True)
    broadcast_radius_meters = db.Column(db.Integer, nullable=True)
    volunteer_resolved_by = db.Column(db.String(100), db.ForeignKey('users.id'), nullable=True)
    volunteer_resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    dispatch_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, server_default=db.func.now())

    survey = db.relationship('Survey', backref='grid_anomalies')

    def to_dict(self):
        import json
        try:
            evidence = json.loads(self.evidence_payload)
        except (json.JSONDecodeError, TypeError):
            evidence = []
        return {
            "id": self.id,
            "survey_id": self.survey_id,
            "hex_id": self.hex_id,
            "system_tag": self.system_tag,
            "z_score": self.z_score,
            "evidence_payload": evidence,
            "status": self.status,
            "hex_sitrep": self.hex_sitrep,
            "broadcast_radius_meters": self.broadcast_radius_meters,
            "volunteer_resolved_by": self.volunteer_resolved_by,
            "volunteer_resolved_at": self.volunteer_resolved_at.isoformat() if self.volunteer_resolved_at else None,
            "dispatch_message": self.dispatch_message,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }