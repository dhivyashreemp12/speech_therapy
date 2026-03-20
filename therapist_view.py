import json
import re
import streamlit as st

import database_mongo as database
from gemini_client import GeminiClient


def _parse_content(content):
    if isinstance(content, str):
        try:
            return json.loads(content)
        except Exception:
            return {}
    return content if isinstance(content, dict) else {}


def _safe_int(value, default=0):
    try:
        return int(value)
    except Exception:
        return default


def _dict_to_bullets(data, indent=0):
    lines = []
    prefix = "  " * indent
    if isinstance(data, dict):
        for key, value in data.items():
            label = str(key).replace("_", " ").title()
            if isinstance(value, (dict, list)):
                lines.append(f"{prefix}- {label}:")
                lines.extend(_dict_to_bullets(value, indent + 1))
            else:
                lines.append(f"{prefix}- {label}: {value}")
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, (dict, list)):
                lines.append(f"{prefix}-")
                lines.extend(_dict_to_bullets(item, indent + 1))
            else:
                lines.append(f"{prefix}- {item}")
    return lines


def _build_plan_generation_context(assessment_summary, therapist, duration_weeks, total_sessions, clinical_note):
    payload = {
        "patient_assessment_summary": assessment_summary,
        "therapist_vision": {
            "name": therapist.get("name", ""),
            "specialization": therapist.get("specialization", "General Specialist"),
            "clinical_note": clinical_note,
        },
        "prescription_constraints": {
            "target_duration_weeks": duration_weeks,
            "target_total_sessions": total_sessions,
            "must_be_therapist_grade": True,
            "must_be_non_generic": True,
            "must_include_re_evaluation_checkpoints": True,
        },
    }
    return json.dumps(payload)


def _infer_total_sessions_from_note(clinical_note, fallback_total):
    if not clinical_note:
        return fallback_total
    m = re.search(r"(\d+)\s*day", clinical_note.lower())
    if not m:
        return fallback_total
    return max(1, _safe_int(m.group(1), fallback_total))


def _session_to_step(activity, idx):
    if isinstance(activity, dict):
        title = activity.get("type", f"Activity {idx}")
        desc = activity.get("content", "Practice task")
        instr = activity.get("instructions", "")
        reps = _safe_int(activity.get("repetitions", 5), 5)
        duration = _safe_int(activity.get("duration_sec", 90), 90)
        success = activity.get("success_criteria", ">=80% target sound clarity with steady pacing.")
        return {
            "id": idx,
            "title": str(title).title(),
            "description": str(desc).strip(),
            "therapist_instruction": str(instr).strip() or "Follow therapist pacing and correction cues.",
            "practice_text": str(desc).strip(),
            "repetitions": max(1, reps),
            "duration_sec": max(30, duration),
            "success_criteria": str(success).strip(),
            "target": str(title).title(),
        }
    return {
        "id": idx,
        "title": f"Activity {idx}",
        "description": str(activity),
        "therapist_instruction": "Follow therapist pacing and correction cues.",
        "practice_text": str(activity),
        "repetitions": 5,
        "duration_sec": 90,
        "success_criteria": ">=80% clarity on target words.",
        "target": "Speech Practice",
    }


def _append_checkpoint(day_data):
    steps = day_data.get("steps", [])
    titles = [str(s.get("title", "")).lower() for s in steps if isinstance(s, dict)]
    if any("checkpoint" in t or "re-evaluation" in t or "progress check" in t for t in titles):
        return day_data

    max_id = 0
    for s in steps:
        max_id = max(max_id, _safe_int(s.get("id", 0), 0))

    steps.append(
        {
            "id": max_id + 1,
            "title": "Therapist Progress Checkpoint",
            "description": "Review articulation, fluency, and language response; adjust next session difficulty.",
            "therapist_instruction": "Document strengths, errors, and the next session adaptation.",
            "practice_text": "Checkpoint reflection: strongest area, weakest area, and specific correction plan.",
            "repetitions": 1,
            "duration_sec": 120,
            "success_criteria": "Checkpoint notes captured with actionable next-step change.",
            "target": "Level Re-evaluation",
        }
    )
    day_data["steps"] = steps
    return day_data


def _is_generic_step(step):
    if not isinstance(step, dict):
        return True
    text = f"{step.get('title', '')} {step.get('description', '')}".lower()
    generic_tokens = [
        "guided speech exercise",
        "follow therapist instructions",
        "practice task",
        "session details are missing",
    ]
    return any(t in text for t in generic_tokens)


def _build_dynamic_day_steps(day_num, focus_area, level, therapist_note):
    focus_map = {
        "articulation": ("consonant precision", "clear sound shaping"),
        "fluency": ("smooth pacing", "controlled rhythm"),
        "language": ("sentence formation", "expressive clarity"),
    }
    focus_title, focus_target = focus_map.get(focus_area, ("speech clarity", "functional speech"))
    note_hint = therapist_note.strip() if therapist_note else "Follow therapist pacing and correction cues."
    passage = (
        f"Day {day_num} practice passage: "
        f"Today I will speak slowly, complete each phrase clearly, and pause between thoughts for better clarity."
    )
    challenge = (
        f"Respond in 4 to 6 sentences on: Describe your daily routine with emphasis on {focus_title}."
    )
    return [
        {
            "id": 1,
            "title": f"{focus_title.title()} Drill",
            "description": f"Practice targeted {focus_title} words using slow, deliberate articulation.",
            "therapist_instruction": f"Use a mirror. 1-second pause between words. {note_hint}",
            "practice_text": (
                f"cap-cab, coat-goat, sip-ship, fan-van. "
                f"Then create 5 short phrases using these words."
            ),
            "repetitions": 8,
            "duration_sec": 180,
            "success_criteria": "At least 7/8 accurate productions with stable pacing.",
            "target": focus_target.title(),
        },
        {
            "id": 2,
            "title": "Therapy Passage Reading",
            "description": "Read therapist passage aloud with controlled breath groups and sentence stress.",
            "therapist_instruction": "Read once slowly, once naturally, then once with expressive prosody.",
            "practice_text": passage,
            "repetitions": 3,
            "duration_sec": 240,
            "success_criteria": "No omitted key words and fewer than 3 major disfluencies.",
            "target": "Reading and prosody",
        },
        {
            "id": 3,
            "title": "Guided Conversation Challenge",
            "description": "Complete structured spontaneous speaking task with self-monitoring.",
            "therapist_instruction": "Speak in complete sentences. Pause between ideas. Self-correct unclear words.",
            "practice_text": challenge,
            "repetitions": 2,
            "duration_sec": 180,
            "success_criteria": "Sustain intelligible speech for 60+ seconds with consistent fluency.",
            "target": f"{level} level spontaneous speech",
        },
    ]


def _hydrate_plan_with_dynamic_content(plan, assessment_summary=None, therapist_note=""):
    if not isinstance(plan, dict):
        return plan
    days = plan.get("days", [])
    if not isinstance(days, list) or not days:
        return plan

    perf = assessment_summary.get("assessment_performance", {}) if isinstance(assessment_summary, dict) else {}
    articulation = _safe_int(perf.get("articulation_score", 0), 0)
    fluency = _safe_int(perf.get("fluency_score", 0), 0)
    language = _safe_int(perf.get("language_score", 0), 0)
    level = assessment_summary.get("patient_level", "Beginner") if isinstance(assessment_summary, dict) else "Beginner"

    focus_area = "articulation"
    if fluency < articulation and fluency <= language:
        focus_area = "fluency"
    elif language < articulation and language < fluency:
        focus_area = "language"

    hydrated_days = []
    for i, day in enumerate(days, start=1):
        if not isinstance(day, dict):
            continue
        day_num = _safe_int(day.get("day", i), i)
        day.setdefault("day", day_num)
        day.setdefault("theme", f"Session {day_num}")
        steps = day.get("steps", [])

        if not isinstance(steps, list) or not steps or all(_is_generic_step(s) for s in steps):
            day["steps"] = _build_dynamic_day_steps(day_num, focus_area, level, therapist_note)
        hydrated_days.append(_append_checkpoint(day))

    plan["days"] = hydrated_days
    plan["total_sessions"] = len(hydrated_days)
    return plan


def _ensure_daywise_plan(plan):
    if not isinstance(plan, dict):
        return None

    if isinstance(plan.get("days"), list) and plan.get("days"):
        norm_days = []
        for i, d in enumerate(plan.get("days", []), start=1):
            if not isinstance(d, dict):
                continue
            d.setdefault("day", i)
            d.setdefault("theme", f"Session {i}")
            d.setdefault("steps", [])
            norm_days.append(_append_checkpoint(d))
        if not norm_days:
            return None
        plan["days"] = norm_days
        plan.setdefault("overall_goal", plan.get("intro", "Speech Rehabilitation"))
        plan.setdefault("total_sessions", len(norm_days))
        return plan

    sessions = plan.get("sessions")
    if not isinstance(sessions, list) or not sessions:
        return None

    days = []
    for i, sess in enumerate(sessions, start=1):
        activities = sess.get("activities", []) if isinstance(sess, dict) else []
        steps = [_session_to_step(act, j + 1) for j, act in enumerate(activities)]
        if not steps:
            steps = [{
                "id": 1,
                "title": "Guided Speech Exercise",
                "description": "Follow therapist instructions for articulation and pacing.",
                "target": "Speech Clarity",
            }]
        day_num = sess.get("day", i) if isinstance(sess, dict) else i
        day_obj = {
            "day": int(day_num),
            "theme": sess.get("focus", f"Session {day_num}") if isinstance(sess, dict) else f"Session {day_num}",
            "steps": steps,
        }
        days.append(_append_checkpoint(day_obj))

    return {
        "overall_goal": plan.get("intro", "Speech Rehabilitation"),
        "estimated_recovery": plan.get("estimated_recovery", "8 weeks"),
        "total_sessions": plan.get("total_sessions", len(days)),
        "days": days,
    }


def _build_local_therapist_plan(assessment_summary, clinical_note, total_sessions, duration_weeks):
    perf = assessment_summary.get("assessment_performance", {}) if isinstance(assessment_summary, dict) else {}
    concerns = assessment_summary.get("primary_concerns", []) if isinstance(assessment_summary, dict) else []
    level = assessment_summary.get("patient_level", "Beginner") if isinstance(assessment_summary, dict) else "Beginner"
    articulation = _safe_int(perf.get("articulation_score", 0), 0)
    fluency = _safe_int(perf.get("fluency_score", 0), 0)
    language = _safe_int(perf.get("language_score", 0), 0)

    low_area = "articulation"
    min_score = articulation
    if fluency < min_score:
        low_area = "fluency"
        min_score = fluency
    if language < min_score:
        low_area = "language"

    theme = {
        "articulation": "Articulation Precision",
        "fluency": "Fluency and Pacing",
        "language": "Language Structuring",
    }.get(low_area, "Speech Rehabilitation")

    days = []
    for d in range(1, total_sessions + 1):
        steps = [
            {
                "id": 1,
                "title": "Warm-up and Breath Control",
                "description": f"3-minute diaphragmatic breathing and oral-motor warm-up focused on {low_area}.",
                "therapist_instruction": "Inhale 4 seconds, exhale 6 seconds; keep shoulders relaxed; then lip/tongue mobility drills.",
                "practice_text": "Breath set x6. Lip trill x10. Tongue tip elevation x10. Controlled syllables: pa-ta-ka.",
                "repetitions": 6,
                "duration_sec": 180,
                "success_criteria": "Complete all warm-up items without breath holding or tension.",
                "target": "Speech Readiness",
            },
            {
                "id": 2,
                "title": "Guided Reading Passage",
                "description": f"Read therapist-assigned passage for session {d} with feedback tracking.",
                "therapist_instruction": "Mark pause points and emphasize target sounds before each run.",
                "practice_text": f"Session {d} passage: I will speak clearly and complete each sentence with steady rhythm and confidence.",
                "repetitions": 3,
                "duration_sec": 240,
                "success_criteria": ">=80% intelligibility and steady pace across all passage runs.",
                "target": "Reading",
            },
            {
                "id": 3,
                "title": "Therapist Progress Checkpoint",
                "description": "Therapist re-evaluates level markers and updates progression.",
                "therapist_instruction": "Record reflection: what improved, what remains difficult, and one next-step goal.",
                "practice_text": "Reflection prompt: Today I improved in ____. I need to improve ____. My next goal is ____.",
                "repetitions": 1,
                "duration_sec": 120,
                "success_criteria": "Patient identifies one concrete strength and one refinement target.",
                "target": "Level Re-evaluation",
            },
        ]
        if d % 3 == 0:
            steps.append(
                {
                    "id": 4,
                    "title": "Challenge Task",
                    "description": "Perform higher-difficulty spontaneous speaking task with timed feedback.",
                    "therapist_instruction": "Speak for 90 seconds on an unfamiliar topic while maintaining clarity and pacing.",
                    "practice_text": "Challenge topic: Explain a memorable event and what you learned from it.",
                    "repetitions": 1,
                    "duration_sec": 120,
                    "success_criteria": "Maintain intelligibility through full response with minimal disfluency spikes.",
                    "target": "Generalization",
                }
            )

        days.append({"day": d, "theme": f"{theme} - Session {d}", "steps": steps})

    return {
        "overall_goal": f"{theme} improvement for {level} patient",
        "estimated_recovery": f"{duration_weeks} weeks",
        "total_sessions": total_sessions,
        "days": days,
        "plan_context": {
            "concerns": ", ".join(concerns) if concerns else "General Speech Therapy",
            "scores": {"articulation": articulation, "fluency": fluency, "language": language},
            "therapist_note": clinical_note.strip() if clinical_note else "Therapist-directed progression.",
        },
    }


def _get_assigned_plans_for_therapist(username):
    plans = database.get_plans(status="assigned")
    return [p for p in plans if p.get("therapist_username") == username]


def _get_total_steps(plan_content):
    days = plan_content.get("days", []) if isinstance(plan_content, dict) else []
    total = 0
    for day in days:
        total += len(day.get("steps", [])) if isinstance(day, dict) else 0
    return total


def render_therapist_dashboard(user):
    _, main_col, _ = st.columns([1, 4, 1])
    with main_col:
        st.markdown(f"<h1 style='text-align: center;'>Specialist Dashboard: {user['name']}</h1>", unsafe_allow_html=True)
        gemini = GeminiClient()

        tab_pending, tab_patients, tab_profile = st.tabs(["Pending Requests", "My Patients", "Profile"])

        with tab_pending:
            render_pending_tab(user, gemini)

        with tab_patients:
            render_my_patients_tab(user)

        with tab_profile:
            render_profile_tab(user)


def render_profile_tab(user):
    st.markdown("### Therapist Profile")
    reviews = database.get_therapist_reviews(user["username"])
    c1, c2 = st.columns(2)
    with c1:
        st.metric("Global Rating", user.get("rating", "5.0"))
    with c2:
        st.metric("Total Reviews", len(reviews))

    with st.form("profile_form"):
        spec = st.text_input("Clinical Specialization", value=user.get("specialization", ""))
        bio = st.text_area("Professional Bio / Credentials", value=user.get("bio", ""))
        if st.form_submit_button("Save Profile"):
            database.update_therapist_profile(user["username"], {"specialization": spec, "bio": bio})
            st.success("Profile updated")
            st.rerun()

    with st.expander("Patient Feedback"):
        if not reviews:
            st.caption("No reviews yet.")
        for r in reviews:
            st.markdown(f"- {r['patient_username']}: {r['comment']} ({int(r['rating'])}/5)")


def render_pending_tab(user, gemini):
    plans = database.get_plans(status="pending")
    plans = [p for p in plans if p.get("therapist_username") == user["username"]]

    if not plans:
        st.info("No pending plan requests at this time.")
        return

    for plan in plans:
        content = _parse_content(plan["content"])
        assessment_summary = content.get("assessment_summary", {})
        draft_plan = content.get("plan_draft")
        if not draft_plan and content.get("sessions"):
            draft_plan = content

        st.markdown(f"### Request: {plan['patient_username']}")
        st.caption(f"Created: {plan['created_at']}")

        latest_assess = database.get_latest_assessment(plan["patient_username"])
        if latest_assess:
            st.markdown("**Initial Assessment**")
            st.markdown(f"- Level: {latest_assess['data'].get('level')}")
            st.markdown(f"- Reasoning: {latest_assess['data'].get('reasoning')}")

        st.markdown("**Assessment Summary Sent by Patient**")
        summary_text = "\n".join(_dict_to_bullets(assessment_summary))
        st.markdown(summary_text if summary_text else "- No summary available")

        duration_weeks = st.number_input("Recovery period (weeks)", min_value=2, max_value=52, value=8, key=f"weeks_{plan['id']}")
        total_sessions = st.number_input("Total sessions", min_value=3, max_value=120, value=12, key=f"sessions_{plan['id']}")
        clinical_note = st.text_area(
            "Therapist strategy/instructions",
            key=f"note_{plan['id']}",
            placeholder="Mention therapy emphasis, level testing checkpoints, and constraints",
        )

        g1, g2 = st.columns(2)
        with g1:
            if st.button("Generate with AI", key=f"gen_{plan['id']}"):
                with st.spinner("Generating therapist-grade session plan..."):
                    effective_total = _infer_total_sessions_from_note(clinical_note, int(total_sessions))
                    gen_context = _build_plan_generation_context(
                        assessment_summary,
                        user,
                        duration_weeks,
                        effective_total,
                        clinical_note,
                    )

                    parsed = None
                    ai_error = None

                    if gemini.is_configured():
                        raw = gemini.generate_session_plan(gen_context)
                        try:
                            parsed = json.loads(raw)
                        except Exception:
                            ai_error = "Primary AI response format invalid"
                    else:
                        ai_error = "Gemini API not configured"

                    draft_plan = _ensure_daywise_plan(parsed)
                    if draft_plan is None and gemini.is_configured():
                        fallback = gemini.generate_intensive_plan(gen_context)
                        draft_plan = _ensure_daywise_plan(fallback)

                    if not draft_plan:
                        draft_plan = _build_local_therapist_plan(
                            assessment_summary=assessment_summary,
                            clinical_note=clinical_note,
                            total_sessions=effective_total,
                            duration_weeks=duration_weeks,
                        )
                        st.warning(f"Using therapist-local fallback plan ({ai_error or 'AI unavailable'}).")

                    draft_plan["estimated_recovery"] = f"{duration_weeks} weeks"
                    draft_plan["total_sessions"] = int(effective_total)
                    draft_plan = _hydrate_plan_with_dynamic_content(
                        draft_plan,
                        assessment_summary=assessment_summary,
                        therapist_note=clinical_note,
                    )
                    content["therapist_note"] = clinical_note
                    content["plan_draft"] = draft_plan
                    database.update_plan_content(plan["id"], content)
                    st.success("Draft created. Review and approve.")
                    st.rerun()

        with g2:
            if st.button("Refine Draft", key=f"ref_{plan['id']}"):
                if not draft_plan:
                    st.error("Generate draft first.")
                else:
                    with st.spinner("Refining..."):
                        raw = gemini.modify_plan(draft_plan, clinical_note or "Refine clinical precision and progression.")
                        try:
                            refined = json.loads(raw)
                        except Exception:
                            refined = {"error": "Invalid refinement output", "raw": raw}
                        normalized = _ensure_daywise_plan(refined)
                        if normalized:
                            normalized = _hydrate_plan_with_dynamic_content(
                                normalized,
                                assessment_summary=assessment_summary,
                                therapist_note=clinical_note or content.get("therapist_note", ""),
                            )
                            content["therapist_note"] = clinical_note or content.get("therapist_note", "")
                            content["plan_draft"] = normalized
                            database.update_plan_content(plan["id"], content)
                            st.success("Draft refined.")
                            st.rerun()
                        else:
                            st.warning("Refinement output invalid; draft unchanged.")

        if draft_plan:
            st.markdown("**Current Draft Plan**")
            st.json(draft_plan)

        a1, a2 = st.columns(2)
        with a1:
            if st.button("Approve and Assign", key=f"app_{plan['id']}"):
                final_plan = _ensure_daywise_plan(content.get("plan_draft"))
                if not isinstance(final_plan, dict) or not final_plan.get("days"):
                    st.error("Generate valid day-wise plan before approval.")
                else:
                    final_plan = _hydrate_plan_with_dynamic_content(
                        final_plan,
                        assessment_summary=assessment_summary,
                        therapist_note=content.get("therapist_note", clinical_note),
                    )
                    database.update_plan_content(plan["id"], final_plan)
                    database.update_plan_status(plan["id"], "assigned")
                    st.success("Plan approved and assigned to patient.")
                    st.rerun()
        with a2:
            if st.button("Reject", key=f"rej_{plan['id']}"):
                database.update_plan_status(plan["id"], "rejected")
                st.rerun()

        st.divider()


def render_my_patients_tab(user):
    assigned_plans = _get_assigned_plans_for_therapist(user["username"])
    if not assigned_plans:
        st.info("No active patients assigned.")
        return

    patient_rows = []
    for p in assigned_plans:
        content = _parse_content(p.get("content", {}))
        total_steps = _get_total_steps(content)
        reports = database.get_reports(p["patient_username"])
        done_keys = set()
        for r in reports:
            try:
                d = json.loads(r["details"])
            except Exception:
                continue
            if d.get("session_id") == p["id"]:
                done_keys.add((d.get("day"), d.get("activity_index")))
        completed = len(done_keys)
        patient_rows.append(
            {
                "patient": p["patient_username"],
                "progress": f"{completed}/{total_steps}" if total_steps > 0 else "0/0",
                "assigned_at": p.get("assigned_at", "N/A"),
                "plan_id": p["id"],
            }
        )

    st.markdown("### My Patient List")
    for row in patient_rows:
        st.markdown(f"- {row['patient']} | Progress: {row['progress']} | Assigned: {row['assigned_at']}")

    patient_names = [r["patient"] for r in patient_rows]
    selected_patient = st.selectbox("Select patient to view full progress", patient_names)
    selected_plan = next((p for p in assigned_plans if p["patient_username"] == selected_patient), None)
    if not selected_plan:
        return

    content = _parse_content(selected_plan.get("content", {}))
    total_steps = _get_total_steps(content)

    st.markdown(f"### Progress Detail: {selected_patient}")
    st.markdown(f"- Plan Goal: {content.get('overall_goal', 'Speech Rehabilitation')}")
    st.markdown(f"- Total Planned Steps: {total_steps}")

    reports = database.get_reports(selected_patient)
    plan_reports = []
    for r in reports:
        try:
            d = json.loads(r["details"])
        except Exception:
            continue
        if d.get("session_id") == selected_plan["id"]:
            plan_reports.append((r, d))

    if not plan_reports:
        st.info("No daily feedback yet for this patient.")
        return

    day_map = {}
    done_keys = set()
    for r, d in plan_reports:
        day = d.get("day", "Unknown")
        day_map.setdefault(day, []).append((r, d))
        done_keys.add((d.get("day"), d.get("activity_index")))

    completed_steps = len(done_keys)
    st.progress((completed_steps / total_steps) if total_steps else 0)
    st.caption(f"Completed Steps: {completed_steps}/{total_steps}")

    st.markdown("### Daily Feedback")
    for day in sorted(day_map.keys()):
        with st.expander(f"Day {day} ({len(day_map[day])} entries)"):
            for r, d in day_map[day]:
                analysis = d.get("analysis", {})
                st.markdown(
                    f"- Step {_safe_int(d.get('activity_index'), 0) + 1}: "
                    f"Pronunciation {analysis.get('pronunciation_score', 0)}%, "
                    f"Fluency {analysis.get('fluency_score', 0)}%"
                )
                if d.get("step_title"):
                    st.caption(f"Task: {d.get('step_title')}")
                if d.get("practice_text"):
                    st.caption(f"Practiced Script: {d.get('practice_text')}")
                st.caption(f"Feedback: {d.get('feedback', 'N/A')}")
                st.caption(f"Time: {r.get('created_at', 'N/A')}")

    if total_steps > 0 and completed_steps >= total_steps:
        p_scores, f_scores = [], []
        for _, d in plan_reports:
            analysis = d.get("analysis", {})
            p_scores.append(_safe_int(analysis.get("pronunciation_score", 0), 0))
            f_scores.append(_safe_int(analysis.get("fluency_score", 0), 0))

        avg_p = round(sum(p_scores) / len(p_scores), 1) if p_scores else 0
        avg_f = round(sum(f_scores) / len(f_scores), 1) if f_scores else 0

        st.markdown("### Overall Completion Report")
        st.success("All planned sessions completed. Final overall report is now available.")
        st.markdown(f"- Average Pronunciation: {avg_p}%")
        st.markdown(f"- Average Fluency: {avg_f}%")
        if avg_p >= 80 and avg_f >= 80:
            st.markdown("- Outcome: Strong improvement; consider level progression.")
        elif avg_p >= 65 or avg_f >= 65:
            st.markdown("- Outcome: Moderate improvement; continue guided reinforcement.")
        else:
            st.markdown("- Outcome: Needs continued intensive intervention and close monitoring.")
