import streamlit as st

def render_references_page():
    _, main_col, _ = st.columns([1, 4, 1])
    
    with main_col:
        st.markdown("<h1 style='text-align: center;'>📚 Clinical Standards & Research</h1>", unsafe_allow_html=True)
        st.markdown("<p style='color: #64748b; font-size: 1.1rem; text-align: center;'>Our AI assessment is grounded in established speech-language pathology publications and standards.</p>", unsafe_allow_html=True)
        
        references = [
            {
                "title": "GFTA-3: Goldman-Fristoe Test of Articulation",
                "description": "The gold standard for assessing articulation of consonant sounds. Used by our AI to identify specific phoneme errors and severity.",
                "type": "Articulation",
                "color": "#6366f1"
            },
            {
                "title": "SSI-4: Stuttering Severity Instrument – 4th Ed",
                "description": "A reliable tool for measuring stuttering severity in children and adults. Our AI uses this for fluency calculation.",
                "type": "Fluency",
                "color": "#a855f7"
            },
            {
                "title": "CELF-5: Clinical Evaluation of Language Fundamentals",
                "description": "Used for evaluating expressive and receptive language logic. Governs the analysis of spontaneous speech tasks.",
                "type": "Language",
                "color": "#06b6d4"
            }
        ]
        
        for ref in references:
            st.markdown(f"""
            <div style="background: white; padding: 25px; border-radius: 20px; border: 1px solid #e2e8f0; margin-bottom: 20px; border-left: 6px solid {ref['color']};">
                <h4 style="margin: 0; color: #1e293b;">{ref['title']}</h4>
                <p style="font-size: 0.8rem; color: {ref['color']}; font-weight: 700; text-transform: uppercase; margin: 5px 0 15px 0;">{ref['type']} Category</p>
                <p style="color: #475569; font-size: 0.95rem; line-height: 1.6;">{ref['description']}</p>
                <p style="font-size: 0.75rem; color: #94a3b8; font-style: italic; margin-top: 15px;">Targeting standard clinical accuracy through AI-pattern matching.</p>
            </div>
            """, unsafe_allow_html=True)

        st.markdown("<div style='margin-top: 40px;'></div>", unsafe_allow_html=True)
        st.markdown("""
        <div style="background: rgba(99, 102, 241, 0.05); padding: 30px; border-radius: 20px; border: 1px dashed #6366f1;">
            <h3 style="margin-top: 0; text-align: center;">Why use standardized references?</h3>
            <p style="color: #475569; text-align: center; max-width: 800px; margin: 0 auto; line-height: 1.7;">
                Using standardized references ensures that AI analysis isn't arbitrary. 
                By comparing audio patterns against these known metrics, we provide a consistent, 
                scientifically-backed evaluation that mirrors the professional judgment of a therapist.
            </p>
        </div>
        """, unsafe_allow_html=True)
