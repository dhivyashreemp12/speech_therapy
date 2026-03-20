import pymongo
from datetime import datetime
import copy
import html
import json
import os
import re
from dotenv import load_dotenv

load_dotenv()

# MongoDB Connection
# Default to localhost if not specified
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
DB_NAME = "therapy_hub"

client = pymongo.MongoClient(MONGO_URI)
db = client[DB_NAME]

# Collections
# users_col = db["users"] # Deprecated
patients_col = db["patients"]
therapists_col = db["therapists"]

plans_col = db["plans"]
reports_col = db["reports"]
reviews_col = db["reviews"] # New: Ratings and feedback


def _clean_plan_text(value):
    text = str(value or "")
    text = html.unescape(text)
    text = text.replace("```", " ")
    if "<" in text and ">" in text:
        text = re.sub(r"<[^>]+>", " ", text, flags=re.DOTALL)
    text = re.sub(r"\b(font-size|color|margin|padding|border|display|flex-wrap|text-transform|letter-spacing)\s*:[^;]+;?", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(div|span|style|class)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_embedded_step_fields(raw_value):
    raw = html.unescape(str(raw_value or "")).replace("```", " ").strip()
    if not raw:
        return {}

    def _extract(pattern):
        m = re.search(pattern, raw, flags=re.IGNORECASE | re.DOTALL)
        if not m:
            return ""
        return _clean_plan_text(m.group(1))

    extracted = {
        "description": _extract(r"What\s+to\s+do</div>\s*<p[^>]*>(.*?)</p>"),
        "therapist_instruction": _extract(r"How\s+to\s+do</div>\s*<p[^>]*>(.*?)</p>"),
        "practice_text": _extract(r"Read\s+aloud</div>\s*<p[^>]*>(.*?)</p>"),
        "success_criteria": _extract(r"Goal\s+to\s+pass:\s*</b>\s*(.*?)</p>"),
        "target": _extract(r"Target:\s*(.*?)</span>"),
    }

    reps_match = re.search(r"Reps:\s*(\d+)", raw, flags=re.IGNORECASE)
    if reps_match:
        extracted["repetitions"] = int(reps_match.group(1))

    duration_match = re.search(r"Duration:\s*([^<]+)</span>", raw, flags=re.IGNORECASE)
    if duration_match:
        duration_label = _clean_plan_text(duration_match.group(1)).lower()
        mins = re.search(r"(\d+)\s*min", duration_label)
        short = re.search(r"(\d+)\s*m(?:in)?\s*(\d+)\s*s", duration_label)
        secs = re.search(r"(\d+)\s*s", duration_label)
        if short:
            extracted["duration_sec"] = (int(short.group(1)) * 60) + int(short.group(2))
        elif mins:
            extracted["duration_sec"] = int(mins.group(1)) * 60
        elif secs:
            extracted["duration_sec"] = int(secs.group(1))

    return {k: v for k, v in extracted.items() if v not in ("", None)}


def _repair_step_payload(step):
    if not isinstance(step, dict):
        return step, False

    repaired = dict(step)
    extracted = {}
    for field in ("description", "therapist_instruction", "practice_text", "success_criteria"):
        extracted.update(_extract_embedded_step_fields(repaired.get(field, "")))

    changed = False
    for key in ("description", "therapist_instruction", "practice_text", "success_criteria", "target"):
        if extracted.get(key) and repaired.get(key) != extracted[key]:
            repaired[key] = extracted[key]
            changed = True

    for key in ("repetitions", "duration_sec"):
        if key in extracted and repaired.get(key) != extracted[key]:
            repaired[key] = extracted[key]
            changed = True

    text_fallbacks = {
        "description": "Therapist-prescribed speech task.",
        "therapist_instruction": "Follow therapist guidance carefully.",
        "practice_text": repaired.get("description") or "Speech practice",
        "success_criteria": "Meet therapist target quality.",
    }
    for key, fallback in text_fallbacks.items():
        current = repaired.get(key, "")
        cleaned = _clean_plan_text(current)
        if current != cleaned and cleaned:
            repaired[key] = cleaned
            changed = True
        elif not cleaned and current:
            repaired[key] = fallback
            changed = True

    return repaired, changed


def _repair_plan_content(content):
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception:
            return content, False
    if not isinstance(content, dict):
        return content, False

    repaired_content = copy.deepcopy(content)
    changed = False

    days = repaired_content.get("days")
    if isinstance(days, list):
        for day in days:
            if not isinstance(day, dict):
                continue
            steps = day.get("steps")
            if not isinstance(steps, list):
                continue
            new_steps = []
            for step in steps:
                repaired_step, step_changed = _repair_step_payload(step)
                new_steps.append(repaired_step)
                changed = changed or step_changed
            day["steps"] = new_steps

    sessions = repaired_content.get("sessions")
    if isinstance(sessions, list):
        for session in sessions:
            if not isinstance(session, dict):
                continue
            activities = session.get("activities")
            if not isinstance(activities, list):
                continue
            new_activities = []
            for activity in activities:
                repaired_activity, activity_changed = _repair_step_payload(activity)
                new_activities.append(repaired_activity)
                changed = changed or activity_changed
            session["activities"] = new_activities

    return repaired_content, changed

def init_db():
    try:
        client.admin.command('ping')
        if not hasattr(init_db, "done"):
            print("MongoDB connected successfully.")
            init_db.done = True
        
        # Seed if empty
        if patients_col.count_documents({}) == 0:
            patients_col.insert_one({
                "username": "patient1",
                "password": "123",
                "role": "patient",
                "name": "John Doe",
                "level": "Intermediate",
                "assessment_done": True
            })
            print("Seeded Patient.")

        if therapists_col.count_documents({}) == 0:
            therapists = [
                {
                    "username": "therapist1", "password": "123", "role": "therapist", "name": "Dr. Sarah Smith",
                    "level": None, "assessment_done": False,
                    "bio": "Specialist in pediatric speech disorders with 10 years of experience.",
                    "rating": 4.8, "specialization": "Pediatric"
                },
                {
                    "username": "therapist2", "password": "123", "role": "therapist", "name": "Dr. James Wilson",
                    "level": None, "assessment_done": False,
                    "bio": "Expert in stroke rehabilitation and aphasia recovery.",
                    "rating": 4.9, "specialization": "Stroke Rehab"
                }
            ]
            therapists_col.insert_many(therapists)
            print("Seeded Therapists.")
            
    except Exception as e:
        print(f"MongoDB Connection Error: {e}")

def get_all_therapists():
    # Return list of therapists (excluding password)
    return list(therapists_col.find({}, {"password": 0, "_id": 0}))

def get_user(username):
    # Check Therapist first
    user = therapists_col.find_one({"username": username})
    if user:
        return user
    
    # Check Patient
    user = patients_col.find_one({"username": username})
    if user:
        return user
        
    return None

def add_user(username, password, role, name):
    # Check both for existence
    if patients_col.find_one({"username": username}) or therapists_col.find_one({"username": username}):
        return False
    
    user_data = {
        "username": username,
        "password": password,
        "role": role,
        "name": name,
        "level": None,
        "assessment_done": False
    }
    
    if role == 'therapist':
        therapists_col.insert_one(user_data)
    else:
        patients_col.insert_one(user_data)
        
    return True

def update_user_level(username, level):
    # Only patients have levels to update
    patients_col.update_one(
        {"username": username},
        {"$set": {"level": level, "assessment_done": True}}
    )

def update_therapist_profile(username, profile_data):
    therapists_col.update_one(
        {"username": username},
        {"$set": profile_data}
    )

def add_review(patient_user, therapist_user, rating, comment):
    review = {
        "patient_username": patient_user,
        "therapist_username": therapist_user,
        "rating": rating,
        "comment": comment,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M")
    }
    reviews_col.insert_one(review)
    
    # Update therapist average rating
    all_reviews = list(reviews_col.find({"therapist_username": therapist_user}))
    if all_reviews:
        avg = sum(r['rating'] for r in all_reviews) / len(all_reviews)
        therapists_col.update_one(
            {"username": therapist_user},
            {"$set": {"rating": round(avg, 1)}}
        )

def get_therapist_reviews(therapist_user):
    return list(reviews_col.find({"therapist_username": therapist_user}, {"_id": 0}))

# ... (rest of file) ...

def get_all_patients():
    # Helper for Therapist Dashboard
    cursor = patients_col.find({})
    return [u['username'] for u in cursor]

def add_plan(patient_user, content, therapist_user=None, status='pending'):
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    
    # Store content as Dict in Mongo (native) instead of JSON string
    # BUT existing app expects JSON string in some places?
    # Let's keep it consistent with SQLite implementation for now to minimize app refactor
    # Or better: Store as Dict, but ensure getters return what app expects?
    # The app uses `json.loads(p['content'])`.
    # So if we store as dict, we should return as dict? 
    # Let's store as Dict for Mongo best practice.
    
    import json
    if isinstance(content, str):
         try:
             content = json.loads(content)
         except:
             pass

    plan_doc = {
        "patient_username": patient_user,
        "therapist_username": therapist_user,
        "content": content,
        "status": status,
        "created_at": created_at,
        "assigned_at": None,
        # 'id' field simulation: Mongo uses _id (ObjectId). 
        # For compatibility, we might need an auto-increment or just use str(_id)
    }
    result = plans_col.insert_one(plan_doc)

    # Keep patient state in sync for product-like workflow visibility.
    patient_state_update = {"plan_status": status}
    if therapist_user:
        patient_state_update["assigned_therapist"] = therapist_user
    patients_col.update_one(
        {"username": patient_user},
        {"$set": patient_state_update}
    )

    return str(result.inserted_id)

def get_plans(patient_username=None, status='pending'):
    query = {"status": status}
    if patient_username:
        query["patient_username"] = patient_username
        
    cursor = plans_col.find(query)
    plans = []
    for doc in cursor:
        # Compatibility mapping
        content_val = doc['content']
        if doc.get("status") == "assigned":
            repaired_content, changed = _repair_plan_content(content_val)
            if changed:
                plans_col.update_one({"_id": doc["_id"]}, {"$set": {"content": repaired_content}})
                content_val = repaired_content
        # App expects stringified JSON for content? 
        # In `therapist_view.py`: `content = json.loads(p['content'])`
        # So we must return a JSON string or update the View.
        # Let's update the View to handle Dict transparently later. 
        # For now, let's dump it back to string if it is a dict to maintain compat without changing View code yet?
        # No, let's serialize it here to be safe.
        if isinstance(content_val, dict):
            content_val = json.dumps(content_val)

        plans.append({
            'id': str(doc['_id']), # Map _id to id
            'patient_username': doc['patient_username'],
            'therapist_username': doc.get('therapist_username'),
            'content': content_val,
            'status': doc['status'],
            'created_at': doc['created_at'],
            'assigned_at': doc.get('assigned_at')
        })
    return plans

def update_plan_status(plan_id, status):
    from bson.objectid import ObjectId
    try:
        oid = ObjectId(plan_id)
    except:
        return # Invalid ID
        
    update_data = {"status": status}
    if status == 'assigned':
        update_data["assigned_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        
    plans_col.update_one({"_id": oid}, {"$set": update_data})

    # Sync patient status for dashboard state.
    plan_doc = plans_col.find_one({"_id": oid})
    if plan_doc:
        patients_col.update_one(
            {"username": plan_doc.get("patient_username")},
            {"$set": {"plan_status": status}}
        )

def update_plan_content(plan_id, content):
    from bson.objectid import ObjectId
    import json
    try:
        oid = ObjectId(plan_id)
    except:
        return False

    if isinstance(content, str):
        try:
            content = json.loads(content)
        except:
            pass

    result = plans_col.update_one({"_id": oid}, {"$set": {"content": content}})
    return result.modified_count > 0

def add_plan_session(plan_id, session_data):
    from bson.objectid import ObjectId
    import json
    try:
        oid = ObjectId(plan_id)
        plan = plans_col.find_one({"_id": oid})
        if not plan: return False
        
        content = plan['content']
        # Ensure Dict
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except:
                return False
        
        # Initialize 'sessions' if missing (legacy support)
        if 'sessions' not in content:
            content['sessions'] = []
            
        # Determine next day index
        next_day = 1
        if content['sessions']:
            try:
                last_day = content['sessions'][-1].get('day', 0)
                next_day = int(last_day) + 1
            except:
                pass
        
        # Inject Day Number
        session_data['day'] = next_day
        content['sessions'].append(session_data)
        
        # Update DB (Store as Dict if we moved to native, or String if legacy)
        # We previously decided to store as Dict in add_plan, but get_plans serializes.
        # Let's store as Dict here.
        plans_col.update_one({"_id": oid}, {"$set": {"content": content}})
        return True
    except Exception as e:
        print(f"Error adding session: {e}")
        return False

def add_report(patient_username, details):
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    
    import json
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except:
            pass
            
    reports_col.insert_one({
        "patient_username": patient_username,
        "details": details,
        "created_at": created_at
    })

def get_reports(patient_username):
    cursor = reports_col.find({"patient_username": patient_username})
    reports = []
    import json
    for doc in cursor:
        details_val = doc['details']
        if isinstance(details_val, dict):
            details_val = json.dumps(details_val)
            
        reports.append({
            'id': str(doc['_id']),
            'patient_username': doc['patient_username'],
            'details': details_val,
            'created_at': doc['created_at']
        })
    return reports

def get_all_patients():
    # Helper for Therapist Dashboard
    cursor = patients_col.find({})
    return [u['username'] for u in cursor]

# Assessment Collection
assessments_col = db["assessments"]

def add_assessment(username, assessment_data):
    # Assessment data should contain details of all 3 steps + final level
    data = {
        "username": username,
        "data": assessment_data,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M")
    }
    assessments_col.insert_one(data)

def get_latest_assessment(username):
    # Get the most recent assessment
    return assessments_col.find_one(
        {"username": username},
        sort=[("created_at", pymongo.DESCENDING)]
    )

def has_pending_plan_request(patient_username, therapist_username=None):
    query = {"patient_username": patient_username, "status": "pending"}
    if therapist_username:
        query["therapist_username"] = therapist_username
    return plans_col.count_documents(query) > 0

def get_latest_plan(patient_username, status=None):
    query = {"patient_username": patient_username}
    if status:
        query["status"] = status
    return plans_col.find_one(query, sort=[("created_at", pymongo.DESCENDING)])
