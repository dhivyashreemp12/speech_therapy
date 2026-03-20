import streamlit as st
import time
from utils import init_session_state, login_user, register_user
from patient_view import render_patient_dashboard
from therapist_view import render_therapist_dashboard
from assessment_view import render_assessment_page
from chatbot_view import render_chatbot_page
from clinical_references_view import render_references_page
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="Speech Therapy Hub", layout="wide", initial_sidebar_state="expanded")

# Premium Dark Mode CSS
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;700&display=swap');
    
    :root {
        --primary-gradient: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%);
        --bg-dark: #0f172a;
        --card-bg: rgba(30, 41, 59, 0.7);
        --card-border: rgba(148, 163, 184, 0.1);
        --text-pure: #f8fafc;
        --text-dim: #94a3b8;
        --accent-glow: 0 0 20px rgba(99, 102, 241, 0.15);
    }

    html, body, [class*="css"] {
        font-family: 'Outfit', sans-serif;
        color: var(--text-pure);
    }
    
    .stApp {
        background: radial-gradient(circle at top right, #1e1b4b 0%, #0f172a 100%);
    }
    
    /* Premium Dark Glassmorphism */
    div[data-testid="stBlock"], .stMetric, .stAlert, .stTabs {
        background: var(--card-bg) !important;
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        border-radius: 20px;
        padding: 24px;
        border: 1px solid var(--card-border) !important;
        box-shadow: var(--accent-glow);
        transition: all 0.3s ease;
    }

    div[data-testid="stBlock"]:hover {
        border-color: rgba(99, 102, 241, 0.3) !important;
        transform: translateY(-2px);
    }

    /* Sidebar Dark Mode */
    [data-testid="stSidebar"] {
        background-color: rgba(15, 23, 42, 0.8) !important;
        backdrop-filter: blur(20px);
        border-right: 1px solid var(--card-border);
    }

    /* Input & Button Styling */
    .stTextInput input, .stTextArea textarea, .stSelectbox [data-baseweb="select"] {
        background-color: rgba(15, 23, 42, 0.5) !important;
        border: 1px solid var(--card-border) !important;
        color: white !important;
        border-radius: 12px !important;
    }

    button[kind="primary"], button[kind="secondary"] {
        background: var(--primary-gradient) !important;
        border: none !important;
        color: white !important;
        border-radius: 10px !important;
        padding: 10px 24px !important;
        font-weight: 600 !important;
        box-shadow: 0 4px 12px rgba(99, 102, 241, 0.3);
    }
    
    /* Metrics Custom */
    .metric-card {
        background: rgba(15, 23, 42, 0.6);
        padding: 20px;
        border-radius: 16px;
        border-left: 5px solid #6366f1;
        margin-bottom: 20px;
    }
    .metric-label {
        font-size: 0.85rem;
        color: var(--text-dim);
        text-transform: uppercase;
        letter-spacing: 1px;
    }
    .metric-value {
        font-size: 1.8rem;
        font-weight: 700;
        color: #f8fafc;
        margin-top: 5px;
    }
</style>
""", unsafe_allow_html=True)

def main():
    init_session_state()
    
    if 'user' not in st.session_state:
        render_login()
    else:
        user = st.session_state['user']
        from database_mongo import get_user
        current_user = get_user(user['username'])

        # Sidebar ONLY for profile and logout
        with st.sidebar:
            st.markdown(f"""
            <div style="text-align: center; padding: 20px 0;">
                <img src="https://ui-avatars.com/api/?name={user['name']}&background=6366f1&color=fff&size=200" style="border-radius: 50%; width: 100px; border: 3px solid white; box-shadow: 0 4px 10px rgba(0,0,0,0.1);">
                <h2 style="margin-top: 15px; font-size: 1.5rem; color: #1e293b;">{user['name'].split()[0]}</h2>
                <span style="background: var(--glass-bg); padding: 4px 12px; border-radius: 20px; font-size: 0.8rem; font-weight: 600; color: #475569; border: 1px solid var(--glass-border);">{user['role'].upper()}</span>
            </div>
            """, unsafe_allow_html=True)
            
            st.divider()
            if st.button("🚪 Sign Out", width='stretch'):
                del st.session_state['user']
                st.rerun()

        # Main Navigation Centered
        if user['role'] == 'patient':
            # Horizontal Navigation Bar
            nav_tabs = ["🏠 Dashboard", "🩺 Assessment", "🤖 AI Therapist", "📚 Research Hub"]
            if st.session_state.pop("go_assessment", False):
                st.session_state["main_nav"] = "🩺 Assessment"
            
            # Use columns to center the radio selector
            _, nav_col, _ = st.columns([1, 4, 1])
            with nav_col:
                default_tab = "🏠 Dashboard" if current_user.get('assessment_done') else "🩺 Assessment"
                choice = st.segmented_control("PRIMARY NAVIGATION", nav_tabs, selection_mode="single", default=default_tab, key="main_nav")
            
            # Autorefresh logic: Only on Dashboard and NOT if recording
            if choice == "🏠 Dashboard":
                st_autorefresh(interval=10000, limit=None, key="dashboard_sync")
            
            st.markdown("<div style='margin-bottom: 30px;'></div>", unsafe_allow_html=True)
            
            # Render Views
            if choice == "🏠 Dashboard":
                render_patient_dashboard(current_user)
            elif choice == "🩺 Assessment":
                render_assessment_page(current_user)
            elif choice == "🤖 AI Therapist":
                render_chatbot_page(current_user)
            elif choice == "📚 Research Hub":
                render_references_page()
                
        elif user['role'] == 'therapist':
            _, nav_col, _ = st.columns([1, 4, 1])
            with nav_col:
                choice = st.segmented_control("PRIMARY NAVIGATION", ["🏠 Dashboard", "📚 Research Hub"], selection_mode="single", default="🏠 Dashboard", key="therapist_nav")
            
            if choice == "🏠 Dashboard":
                st_autorefresh(interval=10000, limit=None, key="therapist_sync")
                render_therapist_dashboard(current_user)
            elif choice == "📚 Research Hub":
                render_references_page()

def render_login():
    st.markdown("""
    <div style='text-align: center; padding-top: 50px;'>
        <h1 style='font-size: 3.5rem; margin-bottom: 10px;'>Speech Therapy Hub</h1>
        <p style='font-size: 1.2rem; color: #64748b; font-weight: 400;'>Advanced AI-Driven Rehabilitation Excellence</p>
    </div>
    """, unsafe_allow_html=True)
    
    col1, col2, col3 = st.columns([1, 1.8, 1])
    
    with col2:
        tab1, tab2 = st.tabs(["🔐 Secure Login", "✨ New Account"])
        
        with tab1:
            with st.form("login_form", clear_on_submit=False):
                st.markdown("<h3 style='margin-bottom: 20px;'>Welcome Back</h3>", unsafe_allow_html=True)
                username = st.text_input("Username", placeholder="Enter your username")
                password = st.text_input("Password", type="password", placeholder="••••••••")
                submit = st.form_submit_button("Sign In")
                
                if submit:
                    user = login_user(username, password)
                    if user:
                        st.session_state['user'] = user
                        st.success("Access Granted. Redirecting...")
                        time.sleep(1)
                        st.rerun()
                    else:
                        st.error("Invalid credentials. Please try again.")
        
        with tab2:
            with st.form("register_form"):
                st.markdown("<h3 style='margin-bottom: 20px;'>Start Your Journey</h3>", unsafe_allow_html=True)
                new_user = st.text_input("Username", placeholder="Choose a unique ID")
                new_pass = st.text_input("Password", type="password", placeholder="••••••••")
                new_name = st.text_input("Full Name", placeholder="e.g. John Doe")
                role = st.selectbox("Role", ["patient", "therapist"])
                submit_reg = st.form_submit_button("Create Account")
                
                if submit_reg:
                    if new_user and new_pass and new_name:
                        if register_user(new_user, new_pass, role, new_name):
                            st.success("Registration Successful! Redirecting to login...")
                            time.sleep(1.5)
                        else:
                            st.error("Username already exists.")
                    else:
                        st.warning("All fields are required.")
        
        st.markdown("<p style='text-align: center; color: #94a3b8; font-size: 0.9rem; margin-top: 20px;'>Demo Credentials: patient1 / 123 | therapist1 / 123</p>", unsafe_allow_html=True)

if __name__ == "__main__":
    main()
