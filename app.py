import os
import io
import base64
from datetime import datetime, date, timedelta
from functools import wraps

import qrcode
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from sqlalchemy import func
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-only-change-this-secret')
db_url = os.getenv('DATABASE_URL', 'sqlite:///ecotrack_local.db')
if db_url.startswith('postgres://'):
    db_url = db_url.replace(
        'postgres://',
        'postgresql+psycopg://',
        1
    )
elif db_url.startswith('postgresql://'):
    db_url = db_url.replace(
        'postgresql://',
        'postgresql+psycopg://',
        1
    )
app.config['SQLALCHEMY_DATABASE_URI'] = db_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_pre_ping': True}
db = SQLAlchemy(app)
migrate = Migrate(app, db)


class Institution(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(140), nullable=False)
    slug = db.Column(db.String(80), unique=True, nullable=False)
    city = db.Column(db.String(100), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    users = db.relationship('User', backref='institution', lazy=True)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('institution.id'), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='student')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class ResourceRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('institution.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    resource_type = db.Column(db.String(20), nullable=False)  # water, energy, waste
    quantity = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(20), nullable=False)
    note = db.Column(db.String(250))
    recorded_on = db.Column(db.Date, nullable=False, default=date.today)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class QRLocation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('institution.id'), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Complaint(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('institution.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    location_id = db.Column(db.Integer, db.ForeignKey('qr_location.id'), nullable=True)
    location_text = db.Column(db.String(140), nullable=False)
    category = db.Column(db.String(40), nullable=False)
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default='Open')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    resolved_at = db.Column(db.DateTime)
    reporter = db.relationship('User', foreign_keys=[user_id])
    location = db.relationship('QRLocation')


class Alert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('institution.id'), nullable=False, index=True)
    resource_type = db.Column(db.String(20), nullable=False)
    message = db.Column(db.String(250), nullable=False)
    threshold = db.Column(db.Float, nullable=False)
    actual_value = db.Column(db.Float, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_read = db.Column(db.Boolean, default=False)


def current_user():
    uid = session.get('user_id')
    return db.session.get(User, uid) if uid else None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            flash('Please log in to continue.', 'warning')
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user().role != 'admin':
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def tenant_query(model):
    return model.query.filter_by(institution_id=current_user().institution_id)


def create_threshold_alert(institution_id, resource_type, quantity):
    limits = {'water': 5000, 'energy': 1000, 'waste': 300}
    if quantity > limits[resource_type]:
        db.session.add(Alert(
            institution_id=institution_id,
            resource_type=resource_type,
            threshold=limits[resource_type],
            actual_value=quantity,
            message=f'{resource_type.title()} entry ({quantity:g}) exceeded the demo daily threshold ({limits[resource_type]:g}).'
        ))


@app.context_processor
def inject_user():
    return {'logged_user': current_user()}


@app.route('/')
def index():
    if current_user():
        return redirect(url_for('dashboard'))
    return render_template('index.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        institution = request.form.get('institution', '').strip()
        city = request.form.get('city', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        if not all([name, institution, city, email, password]):
            flash('Please complete every field.', 'danger')
            return render_template('register.html')
        if len(password) < 8:
            flash('Password must contain at least 8 characters.', 'danger')
            return render_template('register.html')
        if User.query.filter_by(email=email).first():
            flash('An account with this email already exists.', 'danger')
            return render_template('register.html')
        slug_base = ''.join(ch.lower() if ch.isalnum() else '-' for ch in institution).strip('-')[:55] or 'campus'
        slug = slug_base
        suffix = 2
        while Institution.query.filter_by(slug=slug).first():
            slug = f'{slug_base}-{suffix}'
            suffix += 1
        org = Institution(name=institution, slug=slug, city=city)
        db.session.add(org)
        db.session.flush()
        user = User(institution_id=org.id, name=name, email=email, role='admin')
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        session['user_id'] = user.id
        flash('Your institution workspace is ready. You are its administrator.', 'success')
        return redirect(url_for('dashboard'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            session.clear()
            session['user_id'] = user.id
            flash(f'Welcome back, {user.name.split()[0]}!', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid email or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))


@app.route('/dashboard')
@login_required
def dashboard():
    org_id = current_user().institution_id
    today = date.today()
    records = tenant_query(ResourceRecord).order_by(ResourceRecord.recorded_on.desc(), ResourceRecord.id.desc()).limit(8).all()
    totals = {}
    for kind in ['water', 'energy', 'waste']:
        totals[kind] = db.session.query(func.coalesce(func.sum(ResourceRecord.quantity), 0)).filter_by(
            institution_id=org_id, resource_type=kind,
            recorded_on= today
        ).scalar()
    complaints_open = tenant_query(Complaint).filter(Complaint.status != 'Resolved').count()
    alerts = tenant_query(Alert).order_by(Alert.created_at.desc()).limit(5).all()
    # Last seven days, grouped in Python for portability across SQLite/PostgreSQL.
    labels, series = [], {'water': [], 'energy': [], 'waste': []}
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        labels.append(day.strftime('%d %b'))
        for kind in series:
            total = db.session.query(func.coalesce(func.sum(ResourceRecord.quantity), 0)).filter_by(
                institution_id=org_id, resource_type=kind, recorded_on=day).scalar()
            series[kind].append(float(total or 0))
    score = sustainability_score(org_id)
    return render_template('dashboard.html', totals=totals, records=records, complaints_open=complaints_open,
                           alerts=alerts, labels=labels, series=series, score=score)


def sustainability_score(org_id):
    # Transparent demonstration score: lower consumption relative to illustrative targets scores better.
    targets = {'water': 5000, 'energy': 1000, 'waste': 300}
    scores = []
    for kind, target in targets.items():
        total = db.session.query(func.coalesce(func.sum(ResourceRecord.quantity), 0)).filter_by(
            institution_id=org_id, resource_type=kind,
            recorded_on=date.today()).scalar() or 0
        scores.append(max(0, min(100, 100 * (1 - float(total) / (target * 2)))))
    return round(sum(scores) / len(scores))


@app.route('/records', methods=['GET', 'POST'])
@login_required
def records():
    if request.method == 'POST':
        kind = request.form.get('resource_type')
        try:
            quantity = float(request.form.get('quantity', ''))
        except ValueError:
            quantity = -1
        units = {'water': 'litres', 'energy': 'kWh', 'waste': 'kg'}
        if kind not in units or quantity <= 0:
            flash('Choose a resource and enter a quantity greater than zero.', 'danger')
        else:
            try:
                recorded_on = date.fromisoformat(request.form.get('recorded_on', ''))
            except (ValueError, TypeError):
                recorded_on = date.today()
            record = ResourceRecord(institution_id=current_user().institution_id, user_id=current_user().id,
                                    resource_type=kind, quantity=quantity, unit=units[kind],
                                    note=request.form.get('note', '').strip()[:250], recorded_on=recorded_on)
            db.session.add(record)
            create_threshold_alert(current_user().institution_id, kind, quantity)
            db.session.commit()
            flash('Resource record saved successfully.', 'success')
            return redirect(url_for('records'))
    items = tenant_query(ResourceRecord).order_by(ResourceRecord.recorded_on.desc(), ResourceRecord.id.desc()).limit(100).all()
    return render_template('records.html', records=items, now_date=date.today().isoformat())


@app.route('/complaints', methods=['GET', 'POST'])
@login_required
def complaints():
    if request.method == 'POST':
        location = request.form.get('location', '').strip()
        category = request.form.get('category', '')
        description = request.form.get('description', '').strip()
        if not location or category not in ['Water leakage', 'Waste overflow', 'Energy wastage', 'Other'] or len(description) < 8:
            flash('Please provide a location, category and a description of at least 8 characters.', 'danger')
        else:
            db.session.add(Complaint(institution_id=current_user().institution_id, user_id=current_user().id,
                                     location_text=location, category=category, description=description))
            db.session.commit()
            flash('Your report has been submitted.', 'success')
            return redirect(url_for('complaints'))
    items = tenant_query(Complaint).order_by(Complaint.created_at.desc()).all()
    return render_template('complaints.html', complaints=items)


@app.route('/admin/complaints/<int:complaint_id>/status', methods=['POST'])
@admin_required
def update_complaint(complaint_id):
    item = tenant_query(Complaint).filter_by(id=complaint_id).first_or_404()
    status = request.form.get('status')
    if status not in ['Open', 'In Progress', 'Resolved']:
        abort(400)
    item.status = status
    item.resolved_at = datetime.utcnow() if status == 'Resolved' else None
    db.session.commit()
    flash('Complaint status updated.', 'success')
    return redirect(url_for('complaints'))


@app.route('/locations', methods=['GET', 'POST'])
@admin_required
def locations():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if name:
            import secrets
            db.session.add(QRLocation(institution_id=current_user().institution_id, name=name, code=secrets.token_urlsafe(9)))
            db.session.commit()
            flash('QR location created. Open its QR code to print it.', 'success')
            return redirect(url_for('locations'))
        flash('Enter a location name.', 'danger')
    items = tenant_query(QRLocation).order_by(QRLocation.name).all()
    return render_template('locations.html', locations=items)


@app.route('/qr/<code>', methods=['GET', 'POST'])
def qr_report(code):
    location = QRLocation.query.filter_by(code=code).first_or_404()
    if request.method == 'POST':
        category = request.form.get('category', '')
        description = request.form.get('description', '').strip()
        if category not in ['Water leakage', 'Waste overflow', 'Energy wastage', 'Other'] or len(description) < 8:
            flash('Please select a category and enter a useful description.', 'danger')
        else:
            user = current_user()
            db.session.add(Complaint(institution_id=location.institution_id,
                user_id=user.id if user and user.institution_id == location.institution_id else None,
                location_id=location.id, location_text=location.name, category=category, description=description))
            db.session.commit()
            flash('Thank you. Your campus report has been submitted.', 'success')
            return redirect(url_for('qr_report', code=code))
    return render_template('qr_report.html', location=location)


@app.route('/locations/<int:location_id>/qr.png')
@admin_required
def location_qr(location_id):
    location = tenant_query(QRLocation).filter_by(id=location_id).first_or_404()
    target = url_for('qr_report', code=location.code, _external=True)
    image = qrcode.make(target)
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    buffer.seek(0)
    return send_file(buffer, mimetype='image/png', download_name=f'ecotrack-{location.code}.png')


@app.route('/alerts')
@login_required
def alerts():
    items = tenant_query(Alert).order_by(Alert.created_at.desc()).all()
    return render_template('alerts.html', alerts=items)


@app.route('/alerts/<int:alert_id>/read', methods=['POST'])
@login_required
def mark_alert_read(alert_id):
    alert = tenant_query(Alert).filter_by(id=alert_id).first_or_404()
    alert.is_read = True
    db.session.commit()
    return redirect(url_for('alerts'))



@app.route('/admin/users', methods=['GET', 'POST'])
@admin_required
def manage_users():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        role = request.form.get('role', 'student')
        if not name or not email or len(password) < 8 or role not in ['student', 'admin']:
            flash('Enter a name, valid email, password of at least 8 characters and valid role.', 'danger')
        elif User.query.filter_by(email=email).first():
            flash('That email address is already registered.', 'danger')
        else:
            user = User(institution_id=current_user().institution_id, name=name, email=email, role=role)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash('Institution user created successfully.', 'success')
            return redirect(url_for('manage_users'))
    users = tenant_query(User).order_by(User.created_at.desc()).all()
    return render_template('users.html', users=users)


@app.route('/health')
def health():
    try:
        db.session.execute(db.text('SELECT 1'))
        return {'status': 'ok', 'database': 'connected'}, 200
    except Exception:
        return {'status': 'error', 'database': 'unavailable'}, 503


@app.errorhandler(403)
def forbidden(_error):
    return render_template('error.html', code=403, message='You do not have permission to access this page.'), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template('error.html', code=404, message='The page or record could not be found.'), 404


with app.app_context():
    if os.getenv('AUTO_CREATE_DB', '0') == '1':
        db.create_all()


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.getenv('PORT', 5000)), debug=os.getenv('FLASK_DEBUG') == '1')
