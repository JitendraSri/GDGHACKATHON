import os
from flask import Flask, render_template, request, redirect, url_for, session, flash
from pymongo import MongoClient
from bson.objectid import ObjectId
from flask_bcrypt import Bcrypt
from dotenv import load_dotenv
import urllib.parse

load_dotenv()

# Environment Configuration
MONGO_URI = os.getenv('MONGO_URI', "mongodb://localhost:27017/team_registration_db")
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', os.urandom(24))
bcrypt = Bcrypt(app)

# MongoDB Connection
client = MongoClient(MONGO_URI)
db = client['team_registration_db']
users_collection = db['users']
teams_collection = db['teams']

@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password')
        
        if not email or not password:
            flash('Email and password are required!', 'danger')
            return redirect(url_for('register'))
            
        user = users_collection.find_one({'email': email})
        if user:
            if user.get('already_submitted') == True:
                flash('This email has already submitted a team. Access is barred.', 'danger')
            else:
                flash('Email already exists! Please login.', 'danger')
            return redirect(url_for('register'))
        
        hashed_password = bcrypt.generate_password_hash(password).decode('utf-8')
        users_collection.insert_one({
            'email': email, 
            'password': hashed_password,
            'already_submitted': False
        })
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))
        
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password')
        
        user = users_collection.find_one({'email': email})
        
        # 1. Check if email exists and has already submitted (Priority Check)
        if user and user.get('already_submitted') == True:
            flash('This Email ID has already submitted its team details. No further access is allowed.', 'danger')
            return redirect(url_for('login'))
            
        # 2. Check login credentials
        if user and bcrypt.check_password_hash(user['password'], password):
            # 3. Double-check teams collection just to be absolutely sure
            existing_team = teams_collection.find_one({'user_id': str(user['_id'])})
            if existing_team:
                # This handles a case where the user somehow bypassed the flag but has data in teams
                users_collection.update_one({'_id': user['_id']}, {'$set': {'already_submitted': True}})
                flash('Our records show your team details were already stored. Access is barred.', 'danger')
                return redirect(url_for('login'))
                
            session['user_id'] = str(user['_id'])
            session['email'] = user['email']
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid credentials or account does not exist.', 'danger')
            
    return render_template('login.html')

@app.route('/dashboard', methods=['GET', 'POST'])
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    # Critical verification of submission status
    user = users_collection.find_one({'_id': ObjectId(session['user_id'])})
    if not user or user.get('already_submitted') == True:
        flash('Access Revoked: Your submission is already complete.', 'danger')
        session.clear()
        return redirect(url_for('login'))

    if request.method == 'POST':
        team_data = {
            'user_id': session['user_id'],
            'team_name': request.form.get('team_name'),
            'members': [],
            'submitted_at': ObjectId().get_creation_time()
        }
        
        # Collect member details
        for i in range(1, 5):
            name = request.form.get(f'name{i}')
            if i == 1 or (name and name.strip()): # Only include non-empty members (Leader is always internal)
                member = {
                    'role': 'Leader' if i == 1 else f'Member {i}',
                    'name': name,
                    'roll': request.form.get(f'roll{i}'),
                    'college': request.form.get(f'college{i}'),
                    'year': request.form.get(f'year{i}'),
                    'branch': request.form.get(f'branch{i}'),
                    'section': request.form.get(f'section{i}')
                }
                team_data['members'].append(member)
        
        # Atomically update team and mark user as submitted
        try:
            teams_collection.update_one(
                {'user_id': session['user_id']},
                {'$set': team_data},
                upsert=True
            )
            
            users_collection.update_one(
                {'_id': ObjectId(session['user_id'])},
                {'$set': {'already_submitted': True}}
            )
            
            flash('REGISTRATION FINALIZED. Your data has been securely locked. Thank you!', 'success')
            session.clear()
            return redirect(url_for('login'))
        except Exception as e:
            flash(f'An error occurred during finalization: {str(e)}', 'danger')

    team = teams_collection.find_one({'user_id': session['user_id']})
    return render_template('dashboard.html', team=team)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ═══════════════════════════════════════════
# ADMIN PANEL LOGIC
# ═══════════════════════════════════════════

ADMIN_USERNAME = "GDGADMIN"
ADMIN_PASSWORD = "COREADMIN"

@app.route('/admin-portal', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session['admin_logged_in'] = True
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid admin credentials.', 'danger')
            
    return render_template('admin/login.html')

@app.route('/admin-dashboard')
def admin_dashboard():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))
        
    teams = list(teams_collection.find())
    return render_template('admin/dashboard.html', teams=teams)

@app.route('/admin/edit-team/<team_id>', methods=['GET', 'POST'])
def edit_team(team_id):
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    
    if request.method == 'POST':
        updated_data = {
            'team_name': request.form.get('team_name'),
            'members': []
        }
        for i in range(1, 5):
            name = request.form.get(f'name{i}')
            if i == 1 or (name and name.strip()):
                member = {
                    'role': 'Leader' if i == 1 else f'Member {i}',
                    'name': name,
                    'roll': request.form.get(f'roll{i}'),
                    'college': request.form.get(f'college{i}'),
                    'year': request.form.get(f'year{i}'),
                    'branch': request.form.get(f'branch{i}'),
                    'section': request.form.get(f'section{i}')
                }
                updated_data['members'].append(member)
        
        teams_collection.update_one({'_id': ObjectId(team_id)}, {'$set': updated_data})
        flash('Team details updated successfully.', 'success')
        return redirect(url_for('admin_dashboard'))

    team = teams_collection.find_one({'_id': ObjectId(team_id)})
    return render_template('admin/edit_team.html', team=team)

@app.route('/admin/delete-team/<team_id>')
def delete_team(team_id):
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    
    team = teams_collection.find_one({'_id': ObjectId(team_id)})
    if team:
        # Also unlock the user account
        users_collection.update_one({'_id': ObjectId(team['user_id'])}, {'$set': {'already_submitted': False}})
        teams_collection.delete_one({'_id': ObjectId(team_id)})
        flash('Team deleted and user account unlocked.', 'success')
    
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/export/<format>', methods=['POST'])
def export_data(format):
    if not session.get('admin_logged_in'): return redirect(url_for('admin_login'))
    
    import pandas as pd
    from io import BytesIO
    from flask import send_file

    selected_fields = request.form.getlist('fields')
    if not selected_fields:
        flash('Please select at least one field to export.', 'danger')
        return redirect(url_for('admin_dashboard'))

    teams = list(teams_collection.find())
    data = []
    
    for team in teams:
        row = {}
        if 'team_name' in selected_fields: row['Team Name'] = team.get('team_name')
        
        # We handle 4 members
        for i in range(1, 5):
            member = team.get('members', [])[i-1] if len(team.get('members', [])) >= i else {}
            if f'm{i}_name' in selected_fields: row[f'M{i} Name'] = member.get('name')
            if f'm{i}_roll' in selected_fields: row[f'M{i} Roll'] = member.get('roll')
            if f'm{i}_college' in selected_fields: row[f'M{i} College'] = member.get('college')
            if f'm{i}_year' in selected_fields: row[f'M{i} Year'] = member.get('year')
            if f'm{i}_branch' in selected_fields: row[f'M{i} Branch'] = member.get('branch')
            if f'm{i}_section' in selected_fields: row[f'M{i} Section'] = member.get('section')
        data.append(row)

    df = pd.DataFrame(data)

    if format == 'excel':
        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Teams')
        output.seek(0)
        return send_file(output, as_attachment=True, download_name='teams_data.xlsx')

    elif format == 'pdf':
        from fpdf import FPDF
        pdf = FPDF(orientation='L', unit='mm', format='A4')
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.set_font("Arial", size=10)
        
        # Header
        for col in df.columns:
            pdf.cell(40, 10, str(col), 1)
        pdf.ln()
        
        # Data
        for _, row in df.iterrows():
            for val in row:
                pdf.cell(40, 10, str(val), 1)
            pdf.ln()
            
        output = BytesIO()
        pdf_str = pdf.output(dest='S')
        output.write(pdf_str)
        output.seek(0)
        return send_file(output, as_attachment=True, download_name='teams_data.pdf')

    return redirect(url_for('admin_dashboard'))

@app.route('/admin-logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('admin_login'))

if __name__ == '__main__':
    users_collection.create_index("email", unique=True)
    app.run(debug=True)
