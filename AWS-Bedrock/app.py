import streamlit as st
from agent import create_agent

st.set_page_config(page_title="Resume Search Agent", page_icon="🔎")
st.title("🔎 Resume Search Agent")
st.caption("Ask about candidates' skills and experience. Answers come only from the resumes in the Knowledge Base.")

# Streamlit re-runs this whole script on every click, so state lives in session_state
if "agent" not in st.session_state:
    st.session_state.agent = create_agent()
    st.session_state.history = []

with st.sidebar:
    if st.button("New conversation"):
        st.session_state.agent = create_agent()
        st.session_state.history = []
        st.rerun()

for role, text in st.session_state.history:
    with st.chat_message(role):
        st.markdown(text)

if prompt := st.chat_input("e.g. Which candidates know Selenium?"):
    st.session_state.history.append(("user", prompt))
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Searching resumes..."):
            try:
                result = st.session_state.agent(prompt)
                # GPT OSS may also return reasoning blocks; show only the final answer text
                answer = "".join(
                    block["text"] for block in result.message["content"] if "text" in block
                ).strip()

            except Exception as e:
                answer = f"⚠️ Error: {e}"
        st.markdown(answer)
    st.session_state.history.append(("assistant", answer))
