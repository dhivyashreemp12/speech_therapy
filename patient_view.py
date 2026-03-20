import json
import html
import re
from html.parser import HTMLParser as _HTMLParser
import streamlit as st
import plotly.graph_objects as go

from utils import get_patient_sessions, get_patient_reports, add_session_report
from gemini_client import GeminiClient
import database_mongo as database


class _TextExtractor(_HTMLParser):
    def __init__(self):
        super().__init__()
        self._parts = []

    def handle_data(self, data):
        text = data.strip()
        if text:
            self._parts.append(text)

    def get_text(self):
        return " ".join(self._parts)


def _is_generic_step(step):
    if not isinstance(step, dict):
        return True
    text = f"{step.get('title', '')} {step.get('description', '')}".lower()
    return ("therapist guided task" in text) or ("follow therapist instructions" in text)


def _clean_text(value):
    text = str(value or "")
    text = html.unescape(text)
    text = text.replace("```", " ")
    if "<" in text:
        extractor = _TextExtractor()
        try:
            extractor.feed(text)
            parsed = extractor.get_text()
            if parsed:
                text = parsed
            else:
                text = re.sub(r"<[^>]+>", " ", text, flags=re.DOTALL)
        except Exception:
            text = re.sub(r"<[^>]+>", " ", text, flags=re.DOTALL)
    text = re.sub(
        r"\b(font-size|color|margin|padding|border|display|flex-wrap|text-transform|letter-spacing)\s*:[^;,]+[;,]?",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b(div|span|style|class)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _looks_like_markup_payload(raw_value, cleaned_value=""):
    raw = str(raw_value or "").lower()
    cleaned = str(cleaned_value or "").lower()
    raw_markers = (
        "<div", "</div", "<span", "</span", "<p", "</p", "style=", "font-size", "text-transform",
        "&lt;div", "&lt;span", "&lt;p", "rgba(", "letter-spacing", "flex-wrap", "margin:", "padding:", "color:"
    )
    cleaned_markers = ("font-size", "text-transform", "rgba(", "letter-spacing", "flex-wrap", "style=", "color:")
    return any(m in raw for m in raw_markers) or any(m in cleaned for m in cleaned_markers)


def _extract_embedded_step_fields(raw_value):
    raw = html.unescape(str(raw_value or "")).replace("```", " ").strip()
    if not raw:
        return {}

    def _extract(pattern):
        m = re.search(pattern, raw, flags=re.IGNORECASE | re.DOTALL)
        if not m:
            return ""
        return _clean_text(m.group(1))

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
        duration_label = _clean_text(duration_match.group(1)).lower()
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


def _coerce_patient_safe_text(value, fallback=""):
    raw = str(value or "")
    extracted = _extract_embedded_step_fields(raw)
    if extracted.get("practice_text"):
        return extracted["practice_text"]
    cleaned = _clean_text(raw)
    if _looks_like_markup_payload(raw, cleaned):
        return cleaned or fallback
    return cleaned or fallback


def _normalize_step_payload(step, day_num, step_num):
    if not isinstance(step, dict):
        step = {"description": str(step)}

    raw_title = step.get("title", "")
    raw_desc = step.get("description", "")
    raw_inst = step.get("therapist_instruction", "")
    raw_practice = step.get("practice_text", "")
    raw_success = step.get("success_criteria", "")
    extracted_fields = {}
    for raw_value in (raw_desc, raw_inst, raw_practice, raw_success):
        extracted_fields.update(_extract_embedded_step_fields(raw_value))

    title = _clean_text(step.get("title", f"Step {step_num}")) or f"Step {step_num}"
    description = extracted_fields.get("description") or _coerce_patient_safe_text(step.get("description", ""), "Therapist-prescribed speech task.")
    practice_text = extracted_fields.get("practice_text") or _coerce_patient_safe_text(step.get("practice_text", ""), description)
    therapist_instruction = extracted_fields.get("therapist_instruction") or _coerce_patient_safe_text(step.get("therapist_instruction", ""), "Follow therapist guidance carefully.")
    success_criteria = extracted_fields.get("success_criteria") or _coerce_patient_safe_text(step.get("success_criteria", ""), "Meet therapist target quality.")

    has_markup_noise = any(
        [
            _looks_like_markup_payload(raw_title, title),
            _looks_like_markup_payload(raw_desc, description),
            _looks_like_markup_payload(raw_inst, therapist_instruction),
            _looks_like_markup_payload(raw_practice, practice_text),
            _looks_like_markup_payload(raw_success, success_criteria),
        ]
    )
    if has_markup_noise and not extracted_fields:
        description = description if description and not _looks_like_markup_payload(description, description) else "Complete this therapist-guided speech step."
        therapist_instruction = "Breathe steadily. Speak slowly and clearly. Repeat each item with consistent pace."
        practice_text = description
        success_criteria = "Speak clearly with stable pacing for the full repetition set."

    try:
        reps = max(1, int(extracted_fields.get("repetitions", step.get("repetitions", 1))))
    except Exception:
        reps = 1
    try:
        duration_sec = max(30, int(extracted_fields.get("duration_sec", step.get("duration_sec", 90))))
    except Exception:
        duration_sec = 90

    return {
        "id": step.get("id", step_num),
        "title": title,
        "description": description,
        "therapist_instruction": therapist_instruction,
        "practice_text": practice_text,
        "repetitions": reps,
        "duration_sec": duration_sec,
        "success_criteria": success_criteria,
        "target": extracted_fields.get("target") or _clean_text(step.get("target", "Speech Practice")) or "Speech Practice",
        "day": day_num,
    }


def _sanitize_days(days):
    if not isinstance(days, list):
        return days
    out_days = []
    for i, d in enumerate(days, start=1):
        if not isinstance(d, dict):
            continue
        day_num = int(d.get("day", i)) if str(d.get("day", i)).isdigit() else i
        steps = d.get("steps", [])
        if not isinstance(steps, list):
            steps = []
        cleaned_steps = [_normalize_step_payload(s, day_num, j) for j, s in enumerate(steps, start=1)]
        d["day"] = day_num
        d["steps"] = cleaned_steps
        out_days.append(d)
    return out_days


def _render_inline_listen_button(session_id, day_num, step_id, description, therapist_instruction, practice_text, repetitions, duration_sec, success_criteria):
    btn_id = f"listen_{session_id}_{day_num}_{step_id}".replace("-", "_")
    duration_label = _format_duration_label(duration_sec)
    spoken_practice = practice_text.replace(",", ". ")
    reference_text = (
        f"Session {day_num}, step {step_id}. "
        f"Reference guide. "
        f"Your task is: {description}. "
        f"Follow these instructions: {therapist_instruction}. "
        f"Now listen to the practice items. {spoken_practice}. "
        f"Repeat this for {repetitions} repetitions. "
        f"Expected duration is about {duration_label}. "
        f"Your goal is: {success_criteria}."
    )
    html_block = f"""
    <div style="margin: 8px 0 16px 0;">
      <button id="{btn_id}" style="
        background: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%);
        color: white;
        border: 0;
        border-radius: 10px;
        padding: 10px 18px;
        font-weight: 600;
        cursor: pointer;
      ">Listen to Reference</button>
    </div>
    <script>
      (function() {{
        const b = document.getElementById("{btn_id}");
        if (!b) return;
        b.onclick = function() {{
          const text = {json.dumps(reference_text)};
          const u = new SpeechSynthesisUtterance(text);
          u.rate = 0.88;
          u.pitch = 1.0;
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(u);
        }};
      }})();
    </script>
    """
    st.components.v1.html(html_block, height=68)


def _format_duration_label(duration_sec):
    try:
        sec = int(duration_sec)
    except Exception:
        sec = 90
    minutes = sec // 60
    rem = sec % 60
    if rem == 0:
        return f"{minutes} min"
    return f"{minutes}m {rem}s"


def _build_dynamic_legacy_steps(day_num, goal):
    return [
        {
            "id": 1,
            "title": "Warm-up and Clarity Drill",
            "description": f"Session {day_num}: practice controlled breathing and articulation warm-up aligned with {goal}.",
            "therapist_instruction": "Inhale 4s, exhale 6s; then repeat target words clearly.",
            "practice_text": "pa-ta-ka, sip-ship, fan-van, cap-cab",
            "repetitions": 8,
            "duration_sec": 180,
            "success_criteria": ">=80% accurate target sound production.",
            "target": "Speech Readiness",
        },
        {
            "id": 2,
            "title": "Therapy Reading Passage",
            "description": f"Read this aloud for Session {day_num}: I speak clearly, at a steady pace, and complete each sentence with confidence.",
            "therapist_instruction": "Read slowly first, then at natural pace.",
            "practice_text": "I speak clearly, at a steady pace, and complete each sentence with confidence.",
            "repetitions": 3,
            "duration_sec": 240,
            "success_criteria": "No omitted words and stable pacing.",
            "target": "Reading and prosody",
        },
        {
            "id": 3,
            "title": "Conversation Prompt",
            "description": f"Speak for 60 seconds on your day and focus on clear pronunciation in Session {day_num}.",
            "therapist_instruction": "Use complete sentences and pause between ideas.",
            "practice_text": "Describe your day in 6 to 8 sentences.",
            "repetitions": 2,
            "duration_sec": 180,
            "success_criteria": "Sustain clear intelligible speech for 60+ seconds.",
            "target": "Spontaneous speech",
        },
    ]


def _normalize_plan_content(content):
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except Exception:
            return {}
    if not isinstance(content, dict):
        return {}
    if isinstance(content.get("plan_draft"), dict):
        content = content.get("plan_draft", {})

    if isinstance(content.get("days"), list):
        content["days"] = _sanitize_days(content.get("days", []))
    if content.get("days"):
        goal = str(content.get("overall_goal", "Speech Rehabilitation"))
        for i, d in enumerate(content.get("days", []), start=1):
            if not isinstance(d, dict):
                continue
            steps = d.get("steps", [])
            if not isinstance(steps, list) or not steps or all(_is_generic_step(s) for s in steps):
                d["steps"] = _build_dynamic_legacy_steps(int(d.get("day", i)), goal)
            else:
                day_num = int(d.get("day", i))
                d["steps"] = [_normalize_step_payload(s, day_num, j) for j, s in enumerate(steps, start=1)]
        return content
    sessions = content.get("sessions", [])
    if isinstance(sessions, list) and sessions:
        days = []
        for idx, sess in enumerate(sessions, start=1):
            acts = sess.get("activities", []) if isinstance(sess, dict) else []
            steps = []
            for i, a in enumerate(acts, start=1):
                if isinstance(a, dict):
                    steps.append(
                        {
                            "id": i,
                            "title": str(a.get("type", f"Activity {i}")).title(),
                            "description": f"{a.get('content', 'Practice task')}. {a.get('instructions', '')}".strip(),
                            "target": str(a.get("type", "Speech Practice")).title(),
                        }
                    )
                else:
                    steps.append({"id": i, "title": f"Activity {i}", "description": str(a), "target": "Speech Practice"})
            if not steps:
                steps = [{"id": 1, "title": "Guided Exercise", "description": "Follow therapist instructions.", "target": "Speech"}]
            days.append({"day": int(sess.get("day", idx)), "theme": sess.get("focus", f"Session {idx}"), "steps": steps})
        content["days"] = days
        content["overall_goal"] = content.get("overall_goal", content.get("intro", "Speech Rehabilitation"))
    total_sessions = content.get("total_sessions")
    if isinstance(total_sessions, int) and total_sessions > 0:
        goal = str(content.get("overall_goal", "Speech Rehabilitation"))
        content["days"] = [
            {"day": i, "theme": f"Session {i}", "steps": _build_dynamic_legacy_steps(i, goal)}
            for i in range(1, total_sessions + 1)
        ]
    return content


def render_patient_dashboard(user):
    _, main_col, _ = st.columns([1, 4, 1])

    with main_col:
        st.markdown(f"<h1 style='text-align: center;'>Welcome back, {user['name'].split()[0]}</h1>", unsafe_allow_html=True)

        gemini = GeminiClient()

        reports = get_patient_reports(user["username"])
        last_score = "0%"
        if reports:
            try:
                d = json.loads(reports[-1]["details"])
                last_score = f"{d['analysis'].get('pronunciation_score', 0)}%"
            except Exception:
                pass

        sessions = get_patient_sessions(user["username"])

        st.markdown(
            f"""
        <div style="display: flex; gap: 20px; margin-bottom: 30px;">
            <div class="metric-card" style="flex: 1;">
                <div class="metric-label">Proficiency Level</div>
                <div class="metric-value" style="color: #6366f1;">{user.get('level', 'N/A')}</div>
            </div>
            <div class="metric-card" style="flex: 1; border-left-color: #a855f7;">
                <div class="metric-label">Active Plans</div>
                <div class="metric-value" style="color: #a855f7;">{len(sessions)}</div>
            </div>
            <div class="metric-card" style="flex: 1; border-left-color: #22c55e;">
                <div class="metric-label">Latest Score</div>
                <div class="metric-value" style="color: #22c55e;">{last_score}</div>
            </div>
        </div>
        """,
            unsafe_allow_html=True,
        )

        plan_status = user.get("plan_status", "none")
        assigned_therapist = user.get("assigned_therapist", "Not assigned")
        st.markdown(
            f"""
            <div style="background: rgba(15, 23, 42, 0.45); border: 1px solid rgba(99,102,241,0.25); padding: 14px 16px; border-radius: 12px; margin-bottom: 20px;">
                <b>Care Status:</b> {plan_status.title() if isinstance(plan_status, str) else "None"} &nbsp;|&nbsp;
                <b>Assigned Therapist:</b> {assigned_therapist}
            </div>
            """,
            unsafe_allow_html=True,
        )

        tab_sessions, tab_daily, tab_progress, tab_reviews = st.tabs(
            ["Therapy Sessions", "Session Reports", "Overall Progress", "Rate Therapist"]
        )

        with tab_sessions:
            render_sessions_tab(user, gemini)
        with tab_daily:
            render_daily_reports_tab(user)
        with tab_progress:
            render_reports_tab(user)
        with tab_reviews:
            render_reviews_tab(user)


def render_sessions_tab(user, gemini):
    sessions = get_patient_sessions(user["username"])
    reports = get_patient_reports(user["username"])

    if not sessions:
        pending = database.get_plans(user["username"], status="pending")
        if pending:
            therapist_name = pending[0].get("therapist_username", "Therapist")
            st.info(f"Plan request submitted to {therapist_name}. Waiting for therapist review and approval.")
            st.write("Your day-wise sessions will appear here automatically once approved.")
        else:
            st.warning("No active therapy plans found.")
            if st.button("Open Assessment Summary", width="stretch"):
                st.session_state["go_assessment"] = True
                st.rerun()
        return

    total_day_sessions = 0
    for s in sessions:
        normalized = _normalize_plan_content(s.get("content"))
        if isinstance(normalized.get("days"), list):
            total_day_sessions += len(normalized.get("days", []))

    st.markdown("### Approved Therapy Plans")
    st.caption(f"Unlocked plans: {len(sessions)} | Total session days: {total_day_sessions}")
    for idx, session in enumerate(sessions, start=1):
        session_id = session.get("id", f"plan_{idx}")
        content = _normalize_plan_content(session.get("content"))
        plan_goal = content.get("overall_goal", content.get("intro", "Speech Rehabilitation"))

        with st.expander(f"Plan {idx}: {plan_goal}", expanded=(idx == 1)):
            if "days" in content and content.get("days"):
                days = sorted(content.get("days", []), key=lambda d: d.get("day", 0))
                if not days:
                    st.info("Plan exists but session details are missing.")
                    continue

                total_steps = 0
                completed_steps = 0
                completed_key_set = set()
                for r in reports:
                    try:
                        d = json.loads(r["details"])
                    except Exception:
                        continue
                    if d.get("session_id") != session_id:
                        continue
                    completed_key_set.add((d.get("day"), d.get("activity_index")))

                for day_data in days:
                    day_num = day_data.get("day", 0)
                    steps = day_data.get("steps", [])
                    total_steps += len(steps)
                    for step in steps:
                        sid = step.get("id", 1)
                        try:
                            step_index = max(0, int(sid) - 1)
                        except Exception:
                            step_index = 0
                        if (day_num, step_index) in completed_key_set:
                            completed_steps += 1

                st.progress((completed_steps / total_steps) if total_steps else 0)
                st.markdown(
                    f"<p style='text-align: right; color: #94a3b8; font-size: 0.8rem;'>{completed_steps}/{total_steps} TOTAL STEPS COMPLETED</p>",
                    unsafe_allow_html=True,
                )

                for day_data in days:
                    day_num = day_data.get("day", 0)
                    with st.expander(
                        f"Session {day_num}: {day_data.get('theme', 'Therapy Session')}",
                        expanded=(day_num == days[0].get("day", 1)),
                    ):
                        for step in day_data.get("steps", []):
                            render_step_card(user, session, day_data, step, gemini, completed_key_set)
            else:
                st.info("Plan is approved but does not contain day-wise sessions yet.")


def render_step_card(user, session, curr_day, step, gemini, completed_key_set):
    session_id = session.get("id", "session")
    step_no = step.get("id", 1) if isinstance(step, dict) else 1
    step = _normalize_step_payload(step, curr_day.get("day", 1), step_no)
    fallback_fields = {}
    for raw_value in (
        step.get("description", ""),
        step.get("therapist_instruction", ""),
        step.get("practice_text", ""),
        step.get("success_criteria", ""),
    ):
        fallback_fields.update(_extract_embedded_step_fields(raw_value))
    if fallback_fields:
        step["description"] = fallback_fields.get("description", _coerce_patient_safe_text(step.get("description", ""), "Therapist-prescribed speech task."))
        step["therapist_instruction"] = fallback_fields.get("therapist_instruction", _coerce_patient_safe_text(step.get("therapist_instruction", ""), "Follow therapist guidance carefully."))
        step["practice_text"] = fallback_fields.get("practice_text", _coerce_patient_safe_text(step.get("practice_text", ""), step.get("description", "")))
        step["success_criteria"] = fallback_fields.get("success_criteria", _coerce_patient_safe_text(step.get("success_criteria", ""), "Meet therapist target quality."))
        step["target"] = fallback_fields.get("target", step.get("target", "Speech Practice"))
        if "repetitions" in fallback_fields:
            step["repetitions"] = fallback_fields["repetitions"]
        if "duration_sec" in fallback_fields:
            step["duration_sec"] = fallback_fields["duration_sec"]
    step["description"] = _coerce_patient_safe_text(step.get("description", ""), "Therapist-prescribed speech task.")
    step["therapist_instruction"] = _coerce_patient_safe_text(step.get("therapist_instruction", ""), "Follow therapist guidance carefully.")
    step["practice_text"] = _coerce_patient_safe_text(step.get("practice_text", ""), step.get("description", ""))
    step["success_criteria"] = _coerce_patient_safe_text(step.get("success_criteria", ""), "Meet therapist target quality.")
    step_id = step.get("id", 1)
    try:
        step_index = max(0, int(step_id) - 1)
    except Exception:
        step_index = 0

    done = (curr_day.get("day"), step_index) in completed_key_set
    practice_text = step.get("practice_text") or step.get("description", "")
    therapist_instruction = step.get("therapist_instruction") or "Follow therapist guidance carefully."
    repetitions = step.get("repetitions", 1)
    duration_sec = step.get("duration_sec", 90)
    duration_label = _format_duration_label(duration_sec)
    success_criteria = step.get("success_criteria", "Meet therapist target quality.")
    desc_ui = html.escape(step.get("description", ""))
    inst_ui = html.escape(therapist_instruction)
    practice_ui = html.escape(practice_text)
    target_ui = html.escape(step.get("target", "Speech Practice"))
    criteria_ui = html.escape(success_criteria)

    with st.expander(f"Step {step_id}: {step.get('title')}", expanded=(step_id == 1)):
        st.markdown(
            f"""
        <div style="background: rgba(30, 41, 59, 0.4); padding: 20px; border-radius: 14px; border: 1px solid rgba(148, 163, 184, 0.12); margin-bottom: 16px;">
            <div style='font-size: 0.8rem; color: #93c5fd; text-transform: uppercase; letter-spacing: 0.06em; margin-bottom: 4px;'>What to do</div>
            <p style='font-size: 1.1rem; font-weight: 600; color: #f8fafc; line-height: 1.45; margin: 0 0 12px 0;'>{desc_ui}</p>
            <div style='font-size: 0.8rem; color: #93c5fd; text-transform: uppercase; letter-spacing: 0.06em; margin-bottom: 4px;'>How to do</div>
            <p style='color: #cbd5e1; font-size: 0.96rem; margin: 0 0 12px 0;'>{inst_ui}</p>
            <div style='font-size: 0.8rem; color: #93c5fd; text-transform: uppercase; letter-spacing: 0.06em; margin-bottom: 4px;'>Read aloud</div>
            <p style='color: #e2e8f0; font-size: 1rem; margin: 0 0 14px 0;'>{practice_ui}</p>
            <div style='display:flex; gap:10px; flex-wrap: wrap; margin-bottom: 12px;'>
                <span style='background: rgba(99,102,241,0.2); color:#c7d2fe; padding:6px 10px; border-radius:999px; font-size:0.82rem;'>Reps: {repetitions}</span>
                <span style='background: rgba(34,197,94,0.15); color:#bbf7d0; padding:6px 10px; border-radius:999px; font-size:0.82rem;'>Duration: {duration_label}</span>
                <span style='background: rgba(14,165,233,0.15); color:#bae6fd; padding:6px 10px; border-radius:999px; font-size:0.82rem;'>Target: {target_ui}</span>
            </div>
            <p style='color: #94a3b8; font-size: 0.88rem; margin: 0;'><b>Goal to pass:</b> {criteria_ui}</p>
        </div>
        """,
            unsafe_allow_html=True,
        )

        _render_inline_listen_button(session_id, curr_day["day"], step_id, step.get("description", ""), therapist_instruction, practice_text, repetitions, duration_sec, success_criteria)

        audio_buffer = st.audio_input("Record your attempt", key=f"audio_{session_id}_{step_id}_{curr_day['day']}", label_visibility="collapsed")
        if done:
            st.success("Completed. You can still re-record to improve this step.")

        if audio_buffer and st.button("Analyze My Attempt", key=f"btn_{session_id}_{step_id}_{curr_day['day']}", width="stretch"):
            with st.spinner("AI analyzing your articulation..."):
                path = f"temp_{user['username']}_d{curr_day['day']}_s{step_id}.wav"
                with open(path, "wb") as f:
                    f.write(audio_buffer.getvalue())

                feedback = gemini.get_immediate_feedback(practice_text, "User audio input processed")
                analysis_str = gemini.analyze_audio(path, practice_text)
                try:
                    analysis_payload = json.loads(analysis_str)
                except Exception:
                    analysis_payload = {"error": "Invalid analysis format", "raw": analysis_str}

                st.session_state[f"feedback_{session_id}_{step_id}_{curr_day['day']}"] = feedback
                st.session_state[f"analysis_{session_id}_{step_id}_{curr_day['day']}"] = json.dumps(analysis_payload)

                add_session_report(
                    user["username"],
                    {
                        "session_id": session.get("id"),
                        "day": curr_day.get("day"),
                        "activity_index": step_index,
                        "step_title": step.get("title"),
                        "practice_text": practice_text,
                        "therapist_instruction": therapist_instruction,
                        "success_criteria": success_criteria,
                        "analysis": analysis_payload,
                        "feedback": feedback,
                    },
                )
                completed_key_set.add((curr_day.get("day"), step_index))

        if f"feedback_{session_id}_{step_id}_{curr_day['day']}" in st.session_state:
            fb = st.session_state[f"feedback_{session_id}_{step_id}_{curr_day['day']}"]
            ana_str = st.session_state.get(f"analysis_{session_id}_{step_id}_{curr_day['day']}", "{}")
            try:
                ana = json.loads(ana_str)
            except Exception:
                ana = {"pronunciation_score": 80, "fluency_score": 80}

            st.markdown(
                f"""
                <div style="background: rgba(16, 185, 129, 0.1); padding: 20px; border-radius: 15px; border: 1px solid rgba(16, 185, 129, 0.3); margin-top: 20px;">
                    <h4 style="color: #34d399; margin-top: 0;">AI Clinical Feedback</h4>
                    <p style="color: #f8fafc; font-size: 1.05rem; line-height: 1.6;">{fb}</p>
                    <div style="display: flex; gap: 20px; margin-top: 15px;">
                        <div style="flex: 1; text-align: center;">
                            <div style="font-size: 0.7rem; color: #94a3b8; text-transform: uppercase;">Articulation</div>
                            <div style="font-size: 1.5rem; font-weight: 700; color: #34d399;">{ana.get('pronunciation_score', 0)}%</div>
                        </div>
                        <div style="flex: 1; text-align: center;">
                            <div style="font-size: 0.7rem; color: #94a3b8; text-transform: uppercase;">Fluency</div>
                            <div style="font-size: 1.5rem; font-weight: 700; color: #34d399;">{ana.get('fluency_score', 0)}%</div>
                        </div>
                    </div>
                </div>
                <script>
                    var msg = new SpeechSynthesisUtterance({json.dumps('AI feedback available. Check the report below.')});
                    window.parent.speechSynthesis.speak(msg);
                </script>
                """,
                unsafe_allow_html=True,
            )


def render_reports_tab(user):
    reports = get_patient_reports(user["username"])
    if not reports:
        st.info("Start your sessions to see progress metrics.")
        return

    dates, p_scores, f_scores = [], [], []
    for r in reports:
        try:
            d = json.loads(r["details"])
            dates.append(r["created_at"])
            p_scores.append(d["analysis"].get("pronunciation_score", 0))
            f_scores.append(d["analysis"].get("fluency_score", 0))
        except Exception:
            continue

    if dates:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=dates, y=p_scores, name="Pronunciation", line=dict(color="#4facfe", width=3)))
        fig.add_trace(go.Scatter(x=dates, y=f_scores, name="Fluency", line=dict(color="#00f2fe", width=3)))
        fig.update_layout(title="Clinical Progress Over Time", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")


def render_reviews_tab(user):
    st.subheader("Share your Experience")
    sessions = get_patient_sessions(user["username"])
    if not sessions:
        st.write("No therapists to review yet.")
        return

    therapists = list(set([s["therapist_username"] for s in sessions if s.get("therapist_username")]))
    if not therapists:
        st.write("No assigned therapists found.")
        return

    selected_t = st.selectbox("Select Therapist to Rate:", therapists)

    with st.form("review_form"):
        rating = st.slider("Rating", 1, 5, 5)
        comment = st.text_area("Your Feedback")
        if st.form_submit_button("Submit Review"):
            database.add_review(user["username"], selected_t, rating, comment)
            st.success("Thank you for your feedback!")
            st.rerun()


def render_daily_reports_tab(user):
    reports = get_patient_reports(user["username"])
    if not reports:
        st.info("No daily reports yet. Complete session steps to generate reports.")
        return

    sessions = get_patient_sessions(user["username"])
    if not sessions:
        st.info("No assigned session found for day-wise reporting.")
        return

    session_map = {s.get("id"): s for s in sessions}
    grouped = {}
    for report in reports:
        try:
            details = json.loads(report["details"])
        except Exception:
            continue
        sid = details.get("session_id")
        if sid not in session_map:
            continue
        day = details.get("day", "Unknown")
        grouped.setdefault(sid, {}).setdefault(day, []).append((report, details))

    if not grouped:
        st.info("No day-wise entries yet for your approved plans.")
        return

    for sid, day_map in grouped.items():
        plan_obj = session_map.get(sid, {})
        norm_content = _normalize_plan_content(plan_obj.get("content"))
        plan_goal = norm_content.get("overall_goal", "Speech Rehabilitation")
        with st.expander(f"Plan Report: {plan_goal} ({sid})", expanded=False):
            day_keys = list(day_map.keys())
            day_keys.sort(key=lambda d: (isinstance(d, str), d))
            for day in day_keys:
                entries = day_map[day]
                st.markdown(f"**Day {day} ({len(entries)} entries)**")
                for report, details in entries:
                    analysis = details.get("analysis", {})
                    st.markdown(
                        f"""
                        <div style="background: rgba(15, 23, 42, 0.45); padding: 14px; border-radius: 10px; margin-bottom: 12px;">
                            <div><b>Step:</b> {int(details.get('activity_index', 0)) + 1}</div>
                            <div><b>Pronunciation:</b> {analysis.get('pronunciation_score', 0)}%</div>
                            <div><b>Fluency:</b> {analysis.get('fluency_score', 0)}%</div>
                            <div><b>Feedback:</b> {details.get('feedback', 'N/A')}</div>
                            <div><b>Time:</b> {report.get('created_at', 'N/A')}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
