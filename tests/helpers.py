"""Configures test environment with isolated database context."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()


def _test_db_uri() -> str:
    explicit = os.getenv('TEST_DATABASE_URL')
    if explicit:
        return explicit

    main = os.getenv('DATABASE_URL', '')
    if not main:
        raise RuntimeError(
            "Neither TEST_DATABASE_URL nor DATABASE_URL is set. "
            "Cannot determine test database URI."
        )
    # Append test suffix to Database URI.
    derived = re.sub(r'(/[^/?]+)(\?.*)?$', r'\1_test\2', main)
    if derived == main:
        # Fall back to test suffix on failure.
        derived = main.rstrip('/') + '_test'
    return derived


def create_test_app():
    """Return a Flask app configured to use the test database."""
    from app import create_app
    uri = _test_db_uri()
    print(f"[test] Using database: {uri}")
    return create_app(test_config={
        'SQLALCHEMY_DATABASE_URI': uri,
        'WTF_CSRF_ENABLED': False,   # Disable CSRF validation in test scenarios.
    })
