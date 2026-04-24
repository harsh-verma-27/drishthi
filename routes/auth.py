import uuid
from flask import Blueprint, request, session, redirect, url_for, render_template, jsonify
from models import db, User, Skill
from geoalchemy2.elements import WKTElement

auth_bp = Blueprint('auth', __name__)




@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    error = None

    if request.method == 'POST':
        login_id = request.form.get('login_id', '').strip()
        password = request.form.get('password', '').strip()

        user = None

        if '@' in login_id:
            user = User.query.filter_by(email=login_id).first()
        else:
            user = User.query.get(login_id)

        if user and user.check_password(password):
            session.clear()
            session['user_id'] = user.id
            session['role'] = user.role
            session['ngo_id'] = user.ngo_id

            if user.role == 'ngo_admin':
                return redirect(url_for('ngo_dashboard'))
            else:
                return redirect(url_for('volunteer'))
        else:
            error = 'Invalid credentials. Please try again.'

    registered = request.args.get('registered')
    vol_id     = request.args.get('id')
    import os
    return render_template('register.html', error=error,
                           registered=registered, vol_id=vol_id,
                           active_tab='login',
                           GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'))


@auth_bp.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('auth.login'))




@auth_bp.route('/register')
def register():
    import os
    return render_template('register.html',
                           GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'))


@auth_bp.route('/register/volunteer', methods=['POST'])
def register_volunteer():
    name     = request.form.get('name', '').strip()
    ngo_id   = request.form.get('ngo_id', '').strip()
    skills   = request.form.getlist('skills')          # Array of skill tags.
    lat      = request.form.get('lat', '').strip()
    lng      = request.form.get('lng', '').strip()
    password = request.form.get('password', '').strip()

    # Validate registration inputs.
    errors = []
    if not name:
        errors.append("Name is required.")
    if not ngo_id:
        errors.append("Please select an NGO.")
    if not password or len(password) < 4:
        errors.append("Password must be at least 4 characters.")
    if not lat or not lng:
        errors.append("Base location is required. Click the map to set your location.")
    else:
        try:
            float(lat); float(lng)
        except ValueError:
            errors.append("Invalid location coordinates.")
    if errors:
        import os
        return render_template('register.html',
                               GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'),
                               error=' '.join(errors),
                               active_tab='volunteer')

    # Verify NGO existence.
    ngo_exists = User.query.filter_by(role='ngo_admin', ngo_id=ngo_id).first()
    if not ngo_exists:
        import os
        return render_template('register.html',
                               GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'),
                               error='Selected NGO not found.',
                               active_tab='volunteer')

    vol_id = 'VOL-' + uuid.uuid4().hex[:8].upper()

    location = None
    if lat and lng:
        location = WKTElement(f'POINT({float(lng)} {float(lat)})', srid=4326)

    vol = User(
        id=vol_id,
        name=name,
        role='volunteer',
        ngo_id=ngo_id,
        skills=skills if skills else [],
        location=location
    )
    vol.set_password(password)
    db.session.add(vol)
    db.session.commit()

    return redirect(url_for('auth.login') + '?registered=volunteer&id=' + vol_id)


@auth_bp.route('/register/ngo', methods=['POST'])
def register_ngo():
    org_name = request.form.get('org_name', '').strip()
    email    = request.form.get('email', '').strip()
    password = request.form.get('password', '').strip()

    errors = []
    if not org_name:
        errors.append("Organisation name is required.")
    if not email or '@' not in email:
        errors.append("A valid email is required.")
    if not password or len(password) < 6:
        errors.append("Password must be at least 6 characters.")
    if errors:
        import os
        return render_template('register.html',
                               GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'),
                               error=' '.join(errors),
                               active_tab='ngo')

    # Verify email address unicity.
    if User.query.filter_by(email=email).first():
        import os
        return render_template('register.html',
                               GOOGLE_MAPS_API_KEY=os.getenv('GOOGLE_MAPS_API_KEY'),
                               error='An account with that email already exists.',
                               active_tab='ngo')

    ngo_id   = 'NGO-' + uuid.uuid4().hex[:8].upper()
    admin_id = ngo_id   # Use NGO ID as primary key.

    admin = User(
        id=admin_id,
        name=org_name,
        role='ngo_admin',
        email=email,
        ngo_id=ngo_id
    )
    admin.set_password(password)
    db.session.add(admin)
    db.session.commit()

    return redirect(url_for('auth.login') + '?registered=ngo')




@auth_bp.route('/api/register/ngos')
def list_ngos():
    """Return all registered NGOs as [{ngo_id, name}] for the volunteer dropdown."""
    admins = User.query.filter_by(role='ngo_admin').all()
    return jsonify([{"ngo_id": u.ngo_id, "name": u.name} for u in admins])


@auth_bp.route('/api/skills')
def list_skills():
    """Return all skills from the skills table."""
    skills = Skill.query.order_by(Skill.label).all()
    return jsonify([s.to_dict() for s in skills])
