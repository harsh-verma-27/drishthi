from app import app
from models import db

def initialize_database():
    with app.app_context():
        print("Connecting to the database...")
        db.create_all()
        print("Successfully created the database tables!")

if __name__ == '__main__':
    initialize_database()
    