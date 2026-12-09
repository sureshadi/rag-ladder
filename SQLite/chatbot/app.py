"""Ask the claims database questions in plain English.

Run from the SQLite folder:  python -m streamlit run chatbot/app.py
"""

import streamlit as st

SAMPLE_QUESTIONS = (
    "Which test claims are over $1,000?",
    "How many past claims were approved and denied, and for how much in total?",
    "Which test claims were filed more than 14 days after the incident?",
    "What does claim C-103's policy exclude?",
    "Show expected decisions by transport mode.",
)

st.set_page_config(page_title="Claims database chat", layout="wide")

try:
    import claims_sql
except ValueError as error:  # config.ConfigError: a setting in .env has a bad value
    st.error(f"Bad setting in .env: {error}")
    st.stop()
st.title("Ask the claims database")
st.caption(
    "Questions become SQL that runs read-only on claims.db. Names, emails, phone numbers and "
    "dates of birth are hidden and never sent to the model."
)

if claims_sql.missing_key():
    st.error("OPENAI_API_KEY is not set. Copy .env.example to .env in the SQLite folder and add your key.")
    st.stop()

try:
    conn, schema = claims_sql.open_readonly()
    conn.close()  # each question opens its own connection (Streamlit may change threads)
except (FileNotFoundError, RuntimeError) as error:
    st.error(str(error))
    st.stop()

if "messages" not in st.session_state:
    st.session_state.messages = []

with st.sidebar:
    st.header("Settings")
    model = st.selectbox(
        "Model",
        claims_sql.CHAT_MODELS,
        index=claims_sql.CHAT_MODELS.index(claims_sql.DEFAULT_MODEL),
        help="Set the list with OPENAI_MODELS and the default with OPENAI_MODEL in .env",
    )
    show_sql = st.toggle("Show SQL", value=True)
    if st.button("Clear chat"):
        st.session_state.messages = []
        st.rerun()
    st.header("Try asking")
    clicked = None
    for sample in SAMPLE_QUESTIONS:
        if st.button(sample, width="stretch"):
            clicked = sample


def show_result(message: dict) -> None:
    st.markdown(message["content"])
    if message.get("columns"):
        rows = [dict(zip(message["columns"], row)) for row in message["rows"]]
        st.dataframe(rows, hide_index=True)
        if message.get("truncated"):
            st.caption(f"Showing the first {claims_sql.MAX_ROWS} rows.")
    if show_sql and message.get("sql"):
        with st.expander("SQL"):
            st.code(message["sql"], language="sql")


for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.markdown(message["content"])
        else:
            show_result(message)

question = st.chat_input("Ask about claims, policies or decisions") or clicked
if question:
    with st.chat_message("user"):
        st.markdown(question)
    history = [
        {"question": m["question"], "sql": m.get("sql"), "answer": m["content"]}
        for m in st.session_state.messages
        if m["role"] == "assistant"
    ]
    with st.chat_message("assistant"):
        with st.spinner("Writing and running the query…"):
            try:
                conn, schema = claims_sql.open_readonly()
                try:
                    result = claims_sql.ask(question, claims_sql.make_llm(model), conn, schema, history)
                finally:
                    conn.close()
                reply = {
                    "role": "assistant",
                    "question": question,
                    "content": result.answer,
                    "sql": result.sql,
                    "columns": result.columns,
                    "rows": result.rows,
                    "truncated": result.truncated,
                }
            except Exception as error:  # network or API errors: show them instead of crashing
                reply = {"role": "assistant", "question": question, "content": f"Something went wrong: {error}"}
        show_result(reply)
    st.session_state.messages.append({"role": "user", "content": question})
    st.session_state.messages.append(reply)
