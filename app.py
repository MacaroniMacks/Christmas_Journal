import os
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
import firebase_admin
from firebase_admin import credentials, firestore, storage
from datetime import timedelta

# --- SETUP ---
app = Flask(__name__)

# SECURITY: Change these values in your Render Environment Variables!
# For local testing, defaults are provided.
app.secret_key = os.environ.get('SECRET_KEY', 'super_secret_key_for_session_management')
app.permanent_session_lifetime = timedelta(days=7)
ADMIN_CODE = os.environ.get('ADMIN_CODE', 'SantaBoss') # <--- THIS IS YOUR BACKDOOR PASSWORD

# Initialize Firebase
# Checks for environment variable first (for Render deployment), otherwise looks for local file
firebase_creds = os.environ.get('FIREBASE_CREDENTIALS')
if firebase_creds:
    import json
    cred = credentials.Certificate(json.loads(firebase_creds))
else:
    cred = credentials.Certificate("serviceAccountKey.json")

try:
    firebase_admin.get_app()
except ValueError:
    firebase_admin.initialize_app(cred, {
        'storageBucket': 'max-christmas-friends.firebasestorage.app'
    })

db = firestore.client()
bucket = storage.bucket()

# --- ROUTES ---

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        code = request.form.get('secret_code').strip()
        
        # --- 1. BACKDOOR CHECK (Are you the Admin?) ---
        if code == ADMIN_CODE:
            session['is_admin'] = True
            return redirect('/admin')

        # --- 2. FRIEND CHECK (Is it a card code?) ---
        users_ref = db.collection('loves')
        query = users_ref.where('code', '==', code).stream()
        
        friend_data = None
        for doc in query:
            friend_data = doc.to_dict()
            break 
        
        if friend_data:
            session['user'] = friend_data
            return redirect('/holiday-card')
        else:
            flash("Invalid code! Santa is watching... try again.")
            return redirect('/')

    return render_template('index.html') 

@app.route('/holiday-card')
def holiday_card():
    # Only allow if logged in as a friend
    user = session.get('user')
    if not user:
        return redirect('/')
    return render_template('card.html', data=user)

@app.route('/c/<code>')
def preview_card(code):
    """Specific route for the Admin Preview Iframe (No login required)"""
    doc_ref = db.collection('loves').document(code).get()
    if doc_ref.exists:
        friend_data = doc_ref.to_dict()
        return render_template('card.html', data=friend_data)
    else:
        return "Card not found", 404

# --- ADMIN ROUTES (PROTECTED) ---

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    # SECURITY CHECK: Must have entered the Backdoor Code
    if not session.get('is_admin'):
        flash("Unauthorized! Please enter the master code.")
        return redirect('/')

    if request.method == 'POST':
        name = request.form.get('name')
        code = request.form.get('code')
        message = request.form.get('message')
        files = request.files.getlist('photos') 
        
        image_urls = []
        for file in files:
            if file.filename:
                # Store in 'loves/code/filename'
                blob = bucket.blob(f"loves/{code}/{file.filename}")
                blob.upload_from_file(file)
                blob.make_public()
                image_urls.append(blob.public_url)

        # Save to Firestore
        db.collection('loves').document(code).set({
            'name': name,
            'code': code,
            'message': message,
            'images': image_urls,
            'layout_config': [] # Initialize empty layout
        })
        
        flash(f"Successfully created a page for {name}!")
        return redirect('/admin')

    # GET: Show Dashboard
    friends_ref = db.collection('loves').stream()
    all_friends = [doc.to_dict() for doc in friends_ref]
    return render_template('admin.html', all_friends=all_friends)

@app.route('/save_layout/<code>', methods=['POST'])
def save_layout(code):
    # SECURITY CHECK
    if not session.get('is_admin'):
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    try:
        layout_data = request.json.get('layout', [])
        db.collection('loves').document(code).update({
            'layout_config': layout_data
        })
        return jsonify({"status": "success", "message": "Layout saved!"}), 200
    except Exception as e:
        print(f"Error saving layout: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/delete/<code>')
def delete_card(code):
    # SECURITY CHECK
    if not session.get('is_admin'):
        return "Unauthorized", 401
    
    # 1. Check if exists
    doc_ref = db.collection('loves').document(code).get()
    if doc_ref.exists:
        # 2. Delete images from Storage
        blobs = bucket.list_blobs(prefix=f"loves/{code}/")
        for blob in blobs:
            blob.delete()
            
    # 3. Delete from Firestore
    db.collection('loves').document(code).delete()
    flash(f"Card {code} removed.")
    return redirect('/admin')

@app.route('/update_text/<code>', methods=['POST'])
def update_text(code):
    # SECURITY CHECK
    if not session.get('is_admin'):
        return "Unauthorized", 401
    
    new_name = request.form.get('name')
    new_message = request.form.get('message')
    
    db.collection('loves').document(code).update({
        'name': new_name,
        'message': new_message
    })
    
    flash(f"Updated details for {new_name}!")
    return redirect('/admin')

# Logout route (Optional, just clears session)
@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

if __name__ == "__main__":
    # Use the PORT environment variable if it exists, otherwise default to 8080
    port = int(os.environ.get("PORT", 8080))
    # IMPORTANT: host must be '0.0.0.0', not '127.0.0.1' or 'localhost'
    app.run(host="0.0.0.0", port=port)