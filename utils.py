import database_mongo as database
# import database as database # Switched to Mongo
from datetime import datetime

# Initialize DB on first load of utils
database.init_db()

def init_session_state():
    # Session state now only holds current user UI state, 
    # not the full database of users/plans
    pass

def login_user(username, password):
    user = database.get_user(username)
    if user and user['password'] == password:
        return user
    return None

def register_user(username, password, role, name):
    return database.add_user(username, password, role, name)

def get_patient_sessions(patient_username):
    # Retrieve assigned plans
    sessions = database.get_plans(patient_username, status='assigned')
    return sessions

def add_session_report(patient_username, report):
    database.add_report(patient_username, report)

def get_patient_reports(patient_username):
    return database.get_reports(patient_username)

def get_all_patients_list():
    return database.get_all_patients()

def save_assessment_data(username, data):
    database.add_assessment(username, data)
    # Also update user level if present in data
    if 'level' in data:
        database.update_user_level(username, data['level'])

def get_patient_assessment(username):
    return database.get_latest_assessment(username)


def add_pending_plan(patient_username, plan_content):
    database.add_plan(patient_username, plan_content)

def get_pending_plans():
    return database.get_plans(status='pending')

def approve_plan(plan_id):
    database.update_plan_status(plan_id, 'assigned')
    return True

def update_plan_status(plan_id, status):
    database.update_plan_status(plan_id, status)

def add_plan_session(plan_id, session_data):
    return database.add_plan_session(plan_id, session_data)

def generate_pending_plan(username, level):
    from gemini_client import GeminiClient
    import json
    
    gemini = GeminiClient()
    
    # Context for the AI Agent
    patient_details = f"Patient Level: {level}. Goal: Improve speech clarity appropriate for {level} level."
    
    if level == "Beginner":
        patient_details += " Focus on simple phonics and basic words."
    elif level == "Intermediate":
        patient_details += " Focus on sentence structure and moderate pacing."
    elif level == "Advanced":
        patient_details += " Focus on complex articulation and emotional expression."
        
    # Generate plan
    plan_json = gemini.generate_session_plan(patient_details)
    
    try:
        # Validate JSON
        json_content = json.loads(plan_json)
        # Save as PENDING for Therapist Approval
        database.add_plan(username, json_content, therapist_user=None, status="pending")
        return True
    except:
        return False

def get_all_therapists():
    return database.get_all_therapists()
