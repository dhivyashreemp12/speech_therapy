import json
import time
import streamlit as st

from gemini_client import GeminiClient
from utils import save_assessment_data
from database_mongo import (
    get_latest_assessment,
    get_all_therapists,
    add_plan,
    has_pending_plan_request,
    get_latest_plan,
)


def render_assessment_page(user):
    _, main_col, _ = st.columns([1, 4, 1])

    with main_col:
        st.markdown("<h1 style='text-align: center;'>Clinical Speech Assessment</h1>", unsafe_allow_html=True)
        st.markdown(
            "<p style='color: #64748b; font-size: 1.1rem; text-align: center;'>Grounding our evaluation in ASHA standards and research-backed metrics.</p>",
            unsafe_allow_html=True,
        )

        latest_assessment = get_latest_assessment(user["username"])

        if "assess_step" not in st.session_state:
            if user.get("assessment_done") and latest_assessment:
                st.session_state["assess_step"] = 4
                st.session_state["assess_data"] = latest_assessment.get("data", {}).get("steps", {})
                st.session_state["screening"] = latest_assessment.get("data", {}).get("screening", {})
            else:
                st.session_state["assess_step"] = 0
                st.session_state["assess_data"] = {}
                st.session_state["screening"] = {}

        step = st.session_state["assess_step"]
        gemini = GeminiClient()

        progress = max(0, step) / 4
        st.progress(progress)
        st.markdown(
            f"<p style='text-align: right; font-size: 0.8rem; font-weight: 600; color: #6366f1;'>STEP {step} OF 4</p>",
            unsafe_allow_html=True,
        )

        if step == 0:
            render_screening_step()
        elif step == 1:
            render_reading_step(gemini, user)
        elif step == 2:
            render_repetition_step(gemini, user)
        elif step == 3:
            render_spontaneous_step(gemini, user)
        elif step == 4:
            render_final_report(gemini, user)


def render_screening_step():
    st.markdown(
        """
    <div class="metric-card" style="margin-bottom: 25px;">
        <div class="metric-label">Step 0: Initial Screening</div>
    </div>
    """,
        unsafe_allow_html=True,
    )

    with st.form("screening_form"):
        age_group = st.selectbox("Patient Age Group", ["Child (3-12)", "Teen (13-17)", "Adult (18+)"])
        primary_concern = st.multiselect(
            "Primary Concerns",
            [
                "Clarity of Speech",
                "Stuttering/Fluency",
                "Voice Quality",
                "Language Development",
                "Social Communication",
            ],
        )

        st.markdown("<div style='margin-top: 20px;'></div>", unsafe_allow_html=True)
        submitted = st.form_submit_button("Start Personalized Assessment")
        if submitted:
            if not primary_concern:
                st.error("Please select at least one concern.")
            else:
                st.session_state["screening"] = {
                    "age_group": age_group,
                    "concerns": primary_concern,
                }
                st.session_state["assess_step"] = 1
                st.rerun()


def render_reading_step(gemini, user):
    st.markdown(
        """
    <div class="metric-card" style="margin-bottom: 25px; border-left-color: #a855f7;">
        <div class="metric-label">Step 1: Articulation and Clarity (GFTA-3)</div>
    </div>
    """,
        unsafe_allow_html=True,
    )

    if "Child" in st.session_state["screening"].get("age_group", ""):
        reference_text = "The cat sat on the mat. The big blue bird sings a happy song."
    else:
        reference_text = (
            "The Grandfather Passage: You wish to know all about my grandfather. "
            "Well, he is nearly ninety-three years old; he dresses himself in an ancient black frock coat."
        )

    st.markdown(
        f"""
    <div style="background: white; padding: 40px; border-radius: 20px; border: 1px solid #e2e8f0; text-align: center; margin-bottom: 30px; box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.05);">
        <p style="color: #64748b; font-weight: 600; text-transform: uppercase; font-size: 0.8rem; letter-spacing: 1px; margin-bottom: 20px;">Read the following aloud</p>
        <p style="font-size: 1.6rem; font-weight: 700; color: #1e293b; line-height: 1.4;">\"{reference_text}\"</p>
    </div>
    """,
        unsafe_allow_html=True,
    )

    audio_buffer = st.audio_input("Record your voice", key="rec_1")

    if audio_buffer:
        audio_bytes = audio_buffer.getvalue()
        st.audio(audio_bytes, format="audio/wav")

        with st.spinner("Clinical AI analysis in progress..."):
            temp_path = f"temp_assess_p1_{user['username']}.wav"
            with open(temp_path, "wb") as f:
                f.write(audio_bytes)

            analysis = gemini.analyze_audio(temp_path, reference_text)
            st.session_state["assess_data"]["step1"] = analysis

            st.success("Analysis successful. Moving to Fluency Step...")
            time.sleep(1.5)
            st.session_state["assess_step"] = 2
            st.rerun()


def render_repetition_step(gemini, user):
    st.markdown(
        """
    <div class="metric-card" style="margin-bottom: 25px; border-left-color: #06b6d4;">
        <div class="metric-label">Step 2: Fluency and Rhythm (SSI-4)</div>
    </div>
    """,
        unsafe_allow_html=True,
    )

    phrase = "Betty Botter bought some butter, but she said the butter's bitter."

    st.markdown(
        f"""
    <div style="background: white; padding: 40px; border-radius: 20px; border: 1px solid #e2e8f0; text-align: center; margin-bottom: 30px; box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.05);">
        <p style="color: #64748b; font-weight: 600; text-transform: uppercase; font-size: 0.8rem; letter-spacing: 1px; margin-bottom: 20px;">Repeat precisely</p>
        <p style="font-size: 1.6rem; font-weight: 700; color: #1e293b; line-height: 1.4;">\"{phrase}\"</p>
    </div>
    """,
        unsafe_allow_html=True,
    )

    audio_buffer = st.audio_input("Record your voice", key="rec_2")
    if audio_buffer:
        audio_bytes = audio_buffer.getvalue()
        st.audio(audio_bytes, format="audio/wav")

        with st.spinner("Analyzing speech velocity and rhythm..."):
            temp_path = f"temp_assess_p2_{user['username']}.wav"
            with open(temp_path, "wb") as f:
                f.write(audio_bytes)

            analysis = gemini.analyze_audio(temp_path, phrase)
            st.session_state["assess_data"]["step2"] = analysis

            st.success("Capture successful. Moving to Spontaneous Speech...")
            time.sleep(1.5)
            st.session_state["assess_step"] = 3
            st.rerun()


def render_spontaneous_step(gemini, user):
    st.markdown(
        """
    <div class="metric-card" style="margin-bottom: 25px; border-left-color: #f59e0b;">
        <div class="metric-label">Step 3: Functional Communication (ASHA FACS)</div>
    </div>
    """,
        unsafe_allow_html=True,
    )

    st.markdown(
        """
    <div style="background: white; padding: 40px; border-radius: 20px; border: 1px solid #e2e8f0; text-align: center; margin-bottom: 30px; box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.05);">
        <p style="color: #64748b; font-weight: 600; text-transform: uppercase; font-size: 0.8rem; letter-spacing: 1px; margin-bottom: 20px;">Spontaneous Speech Prompt</p>
        <p style="font-size: 1.4rem; font-weight: 600; color: #1e293b; line-height: 1.4;">Describe your typical morning routine in 3-4 sentences.</p>
    </div>
    """,
        unsafe_allow_html=True,
    )

    audio_buffer = st.audio_input("Record your voice", key="rec_3")
    if audio_buffer:
        audio_bytes = audio_buffer.getvalue()
        st.audio(audio_bytes, format="audio/wav")

        with st.spinner("Integrating final results and scoring..."):
            temp_path = f"temp_assess_p3_{user['username']}.wav"
            with open(temp_path, "wb") as f:
                f.write(audio_bytes)

            analysis = gemini.analyze_audio(temp_path, "Spontaneous speech about morning routine")
            st.session_state["assess_data"]["step3"] = analysis

            result = gemini.assess_comprehensive(st.session_state["assess_data"])
            final_level = result.get("level", "Beginner")
            reasoning = result.get("reasoning", "Analysis complete.")

            result_data = {
                "screening": st.session_state["screening"],
                "steps": st.session_state["assess_data"],
                "level": final_level,
                "reasoning": reasoning,
                "scores": {
                    "articulation": result.get("articulation_score", 85),
                    "fluency": result.get("fluency_score", 90),
                    "language": result.get("language_score", 88),
                },
                "timestamp": time.strftime("%Y-%m-%d %H:%M"),
            }

            save_assessment_data(user["username"], result_data)
            st.session_state["user"]["level"] = final_level

            st.success("Assessment complete. Therapist review is required before sessions are unlocked.")
            time.sleep(1.5)
            st.session_state["assess_step"] = 4
            st.rerun()


def render_final_report(gemini, user):
    st.markdown("<h2 style='text-align: center;'>Clinical Assessment Report</h2>", unsafe_allow_html=True)

    level = st.session_state["user"].get("level", "Beginner")

    st.markdown(
        f"""
    <div style="text-align: center; padding: 40px; background: white; border-radius: 25px; margin-bottom: 30px; border: 2px solid #6366f1; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.1);">
        <p style="text-transform: uppercase; font-size: 0.9rem; letter-spacing: 2px; color: #64748b; margin-bottom: 10px;">Assigned Proficiency Level</p>
        <h1 style="font-size: 4rem; margin: 0; background: linear-gradient(135deg, #6366f1 0%, #a855f7 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent;">{level}</h1>
    </div>
    """,
        unsafe_allow_html=True,
    )

    latest = get_latest_assessment(user["username"])
    scores = (latest or {}).get("data", {}).get("scores", {"articulation": 0, "fluency": 0, "language": 0})

    st.markdown(
        f"""
    <div style="display: flex; gap: 20px; margin-bottom: 30px;">
        <div class="metric-card" style="flex: 1; text-align: center;">
            <div class="metric-label">Articulation</div>
            <div class="metric-value" style="color: #6366f1;">{scores['articulation']}%</div>
        </div>
        <div class="metric-card" style="flex: 1; text-align: center; border-left-color: #a855f7;">
            <div class="metric-label">Fluency</div>
            <div class="metric-value" style="color: #a855f7;">{scores['fluency']}%</div>
        </div>
        <div class="metric-card" style="flex: 1; text-align: center; border-left-color: #06b6d4;">
            <div class="metric-label">Language</div>
            <div class="metric-value" style="color: #06b6d4;">{scores['language']}%</div>
        </div>
    </div>
    """,
        unsafe_allow_html=True,
    )

    try:
        reasoning = latest["data"].get("reasoning", "Analysis complete.") if latest else "Analysis complete."
        st.markdown(
            f"""
        <div style="background: rgba(99, 102, 241, 0.05); padding: 25px; border-radius: 15px; border-left: 6px solid #6366f1; margin-bottom: 40px;">
            <h4 style="margin-top: 0; color: #1e293b;">Scientific AI Reasoning</h4>
            <p style="color: #475569; line-height: 1.6;">{reasoning}</p>
        </div>
        """,
            unsafe_allow_html=True,
        )
    except Exception:
        st.info("Reasoning details are being compiled.")

    # Point-wise summary (non-JSON) for patient
    if latest and latest.get("data"):
        data = latest["data"]
        screening = data.get("screening", {})
        concerns = screening.get("concerns", [])
        scores = data.get("scores", {})
        st.markdown("### Assessment Summary")
        st.markdown(f"- Level: {data.get('level', 'Beginner')}")
        st.markdown(f"- Age Group: {screening.get('age_group', 'N/A')}")
        st.markdown(f"- Primary Concerns: {', '.join(concerns) if concerns else 'N/A'}")
        st.markdown(f"- Articulation Score: {scores.get('articulation', 0)}%")
        st.markdown(f"- Fluency Score: {scores.get('fluency', 0)}%")
        st.markdown(f"- Language Score: {scores.get('language', 0)}%")

    # Improvement guidance after assessment
    try:
        if latest and latest.get("data"):
            improve = gemini.get_improvement_suggestions(level, latest["data"])
            tips = improve.get("tips", [])
            if tips:
                st.markdown(
                    """
                    <div style="background: rgba(16, 185, 129, 0.08); padding: 20px; border-radius: 15px; border-left: 6px solid #10b981; margin-bottom: 20px;">
                        <h4 style="margin-top: 0; color: #065f46;">Improvement Feedback</h4>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                for tip in tips:
                    st.write(f"- {tip}")
            msg = improve.get("encouragement_speech")
            if msg:
                st.success(msg)
    except Exception:
        st.info("Improvement feedback will be available shortly.")

    latest_pending = get_latest_plan(user["username"], status="pending")
    latest_assigned = get_latest_plan(user["username"], status="assigned")

    if latest_assigned:
        st.markdown("<h3 style='text-align: center; margin-bottom: 20px;'>Plan Approved and Assigned</h3>", unsafe_allow_html=True)
        st.success("Your therapist has approved your plan. Start sessions from Dashboard > Therapy Sessions.")
        try:
            assigned_content = latest_assigned.get("content", {})
            if isinstance(assigned_content, str):
                assigned_content = json.loads(assigned_content)
            st.markdown(f"- Assigned Therapist: {latest_assigned.get('therapist_username', 'N/A')}")
            st.markdown(f"- Plan Goal: {assigned_content.get('overall_goal', assigned_content.get('intro', 'Speech Rehabilitation'))}")
        except Exception:
            pass
        if st.button("Go To Dashboard", width="stretch"):
            st.rerun()
        return

    if latest_pending:
        st.markdown("<h3 style='text-align: center; margin-bottom: 20px;'>Therapist Review In Progress</h3>", unsafe_allow_html=True)
        st.info(f"Request already sent to therapist: {latest_pending.get('therapist_username', 'N/A')}. Waiting for approval.")
        if st.button("Go To Dashboard", width="stretch"):
            st.rerun()
        return

    st.markdown("<h3 style='text-align: center; margin-bottom: 20px;'>Next Step: Therapist Review Required</h3>", unsafe_allow_html=True)
    col1, col2 = st.columns(2)
    with col1:
        if st.button("Go To Dashboard", width="stretch"):
            st.rerun()
    with col2:
        if st.button("Request Therapist Plan Review", width="stretch"):
            st.session_state["show_therapist_selection"] = True
            st.rerun()

    if st.session_state.get("show_therapist_selection"):
        render_therapist_profiles_ui(gemini, user)


def render_therapist_profiles_ui(gemini, user):
    st.markdown("<div style='margin-top: 50px;'></div>", unsafe_allow_html=True)
    st.markdown("<h2 style='text-align: center;'>Select your Clinical Specialist</h2>", unsafe_allow_html=True)
    therapists = get_all_therapists()

    for therapist in therapists:
        st.markdown(
            f"""
        <div style="background: white; padding: 25px; border-radius: 20px; border: 1px solid #e2e8f0; margin-bottom: 20px; display: flex; align-items: center; gap: 20px; box-shadow: 0 4px 6px rgba(0,0,0,0.02);">
            <img src="https://ui-avatars.com/api/?name={therapist['name']}&background=6366f1&color=fff&size=200" style="width: 80px; border-radius: 50%; border: 3px solid #f1f5f9;">
            <div style="flex-grow: 1;">
                <h4 style="margin: 0; color: #1e293b;">{therapist['name']}</h4>
                <p style="font-size: 0.8rem; color: #6366f1; font-weight: 700; text-transform: uppercase; margin: 4px 0;">{therapist.get('specialization', 'General Specialist')}</p>
                <p style="color: #64748b; font-size: 0.9rem; line-height: 1.5; margin: 8px 0 0 0;">{therapist.get('bio', '')}</p>
            </div>
            <div style="text-align: right;">
                <div style="color: #ffc107; font-weight: 700; font-size: 1.2rem; margin-bottom: 15px;">Rating {therapist.get('rating', '5.0')}</div>
            </div>
        </div>
        """,
            unsafe_allow_html=True,
        )

        if st.button(f"Choose {therapist['name'].split()[-1]}", key=f"sel_{therapist['username']}", width="stretch"):
            with st.spinner("Sharing clinical report with specialist..."):
                if has_pending_plan_request(user["username"], therapist["username"]):
                    st.warning("A pending request already exists for this therapist. Please wait for approval.")
                    return

                latest_assess = get_latest_assessment(user["username"])
                if not latest_assess:
                    st.error("Assessment report not found. Please complete assessment again.")
                    return

                assessment_summary = build_patient_plan_context(latest_assess["data"], therapist)
                summary_text = (
                    f"Level: {assessment_summary.get('patient_level', 'Beginner')}; "
                    f"Concerns: {', '.join(assessment_summary.get('primary_concerns', []))}; "
                    f"Scores: articulation {assessment_summary.get('assessment_performance', {}).get('articulation_score', 0)}, "
                    f"fluency {assessment_summary.get('assessment_performance', {}).get('fluency_score', 0)}, "
                    f"language {assessment_summary.get('assessment_performance', {}).get('language_score', 0)}; "
                    f"Reasoning: {assessment_summary.get('assessment_performance', {}).get('clinical_reasoning', '')}"
                )

                # Generate initial day-wise draft immediately in request flow.
                initial_draft = gemini.generate_intensive_plan(summary_text)
                plan_request = {
                    "request_type": "assessment_plan_request",
                    "assessment_summary": assessment_summary,
                    "plan_draft": initial_draft
                }
                add_plan(user["username"], plan_request, therapist_user=therapist["username"], status="pending")
                st.success("Assessment summary sent and day-wise draft prepared. Therapist can refine and approve.")
                time.sleep(1.5)
                st.session_state["show_therapist_selection"] = False
                st.rerun()


def _safe_parse_step(step_value):
    if isinstance(step_value, dict):
        return step_value
    if isinstance(step_value, str):
        try:
            return json.loads(step_value)
        except Exception:
            return {"raw": step_value}
    return {}


def _derive_therapy_type(screening):
    concerns = screening.get("concerns", [])
    concern_map = {
        "Clarity of Speech": "Articulation Therapy",
        "Stuttering/Fluency": "Fluency Shaping and Stuttering Modification",
        "Voice Quality": "Voice Therapy",
        "Language Development": "Language Intervention",
        "Social Communication": "Pragmatic/Social Communication Therapy",
    }
    therapy_types = [concern_map[c] for c in concerns if c in concern_map]
    return therapy_types if therapy_types else ["General Speech Therapy"]


def build_patient_plan_context(assessment_data, therapist):
    screening = assessment_data.get("screening", {})
    scores = assessment_data.get("scores", {})
    steps = assessment_data.get("steps", {})

    context = {
        "patient_level": assessment_data.get("level", "Beginner"),
        "age_group": screening.get("age_group", "Adult (18+)"),
        "primary_concerns": screening.get("concerns", []),
        "therapy_types_required": _derive_therapy_type(screening),
        "assessment_performance": {
            "articulation_score": scores.get("articulation", 0),
            "fluency_score": scores.get("fluency", 0),
            "language_score": scores.get("language", 0),
            "clinical_reasoning": assessment_data.get("reasoning", ""),
            "step1_findings": _safe_parse_step(steps.get("step1", {})),
            "step2_findings": _safe_parse_step(steps.get("step2", {})),
            "step3_findings": _safe_parse_step(steps.get("step3", {})),
        },
        "assigned_therapist": {
            "name": therapist.get("name", ""),
            "specialization": therapist.get("specialization", "General Specialist"),
        },
        "plan_policy": {
            "must_be_non_generic": True,
            "must_include_targeted_exercises": True,
            "must_map_each_session_to_primary_deficits": True,
        },
    }
    return context
