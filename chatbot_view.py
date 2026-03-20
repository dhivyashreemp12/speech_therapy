import streamlit as st
from gemini_client import GeminiClient

def render_chatbot_page(user):
    _, main_col, _ = st.columns([1, 4, 1])
    
    with main_col:
        st.markdown("<h1 style='text-align: center;'>🤝 Hope: Your AI Speech Assistant</h1>", unsafe_allow_html=True)
        st.markdown("<p style='color: #64748b; font-size: 1.1rem; text-align: center;'>Ask me anything about your exercises, progress, or speech therapy in general.</p>", unsafe_allow_html=True)
        
        gemini = GeminiClient()
        
        if "messages" not in st.session_state:
            st.session_state.messages = []

        # Chat Container
        chat_placeholder = st.container()

        # Display chat history in the placeholder
        with chat_placeholder:
            for message in st.session_state.messages:
                with st.chat_message(message["role"]):
                    st.markdown(f"<div style='font-size: 1.05rem; line-height: 1.6;'>{message['content']}</div>", unsafe_allow_html=True)

        # Chat input
        if prompt := st.chat_input("How can I help you today?"):
            st.session_state.messages.append({"role": "user", "content": prompt})
            with chat_placeholder:
                with st.chat_message("user"):
                    st.markdown(f"<div style='font-size: 1.05rem; line-height: 1.6;'>{prompt}</div>", unsafe_allow_html=True)

            with chat_placeholder:
                with st.chat_message("assistant"):
                    with st.spinner("Refining clinical response..."):
                        context = {
                            "level": user.get('level', 'Beginner'),
                            "name": user.get('name', 'Patient'),
                            "assessment_done": user.get('assessment_done', False)
                        }
                        response = gemini.get_chatbot_response(prompt, context)
                        st.markdown(f"<div style='font-size: 1.05rem; line-height: 1.6;'>{response}</div>", unsafe_allow_html=True)
                        st.session_state.messages.append({"role": "assistant", "content": response})
