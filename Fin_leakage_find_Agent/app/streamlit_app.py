"""Local document chatbot: upload files to Pinecone and ask questions about them.

Run from the Fin_leakage_find_Agent folder:  python -m streamlit run app/streamlit_app.py
"""

import streamlit as st

st.set_page_config(page_title="Document chatbot", layout="wide")

try:
    from ingestion import config
    from ingestion import ask_contracts
    from ingestion import ingest_contracts, read_contracts
    from ingestion import vector_store
except ValueError as error:  # config.ConfigError: a setting in .env has a bad value
    st.error(f"Bad setting in .env: {error}")
    st.stop()

ALL_DOCUMENTS = "All documents"
st.title("Chat with your documents")

missing = config.missing_keys()
if missing:
    st.error(f"Missing {', '.join(missing)}. Add them to .env in the Fin_leakage_find_Agent folder, then reload.")
    st.code("cp .env.example .env\n# then edit .env:\nOPENAI_API_KEY=sk-...\nPINECONE_API_KEY=pcsk_...", language="bash")
    st.stop()


@st.cache_resource(show_spinner="Connecting to the vector database...")
def get_store():
    return vector_store.connect()


@st.cache_resource
def get_llm(model: str):
    return ask_contracts.make_llm(model)


try:
    kb = get_store()
except Exception as error:
    st.error(f"Could not connect to the vector database: {error}")
    st.stop()

if "messages" not in st.session_state:
    st.session_state.messages = []


def add_files(named_files: list[tuple[str, bytes]]) -> None:
    for name, data in named_files:
        with st.status(f"Adding {name}...", expanded=False) as status:
            try:
                count = ingest_contracts.ingest_file(kb, name, data, progress=status.write)
            except Exception as error:
                status.update(label=f"Could not add {name}", state="error")
                st.error(f"{name}: {error}")
            else:
                status.update(label=f"Added {name} ({count} chunks)", state="complete")


# ---------- sidebar ----------

with st.sidebar:
    st.header("Documents")
    uploads = st.file_uploader(
        "Upload .txt, .md or .pdf files", type=["txt", "md", "pdf"], accept_multiple_files=True
    )
    if st.button("Add to knowledge base", disabled=not uploads, type="primary"):
        add_files([(f.name, f.getvalue()) for f in uploads])
    if st.button(f"Load sample docs ({read_contracts.DOCS_DIR.parent.name}/{read_contracts.DOCS_DIR.name})"):
        add_files([(p.name, p.read_bytes()) for p in read_contracts.find_files([read_contracts.DOCS_DIR])])

    st.subheader("In the knowledge base")
    try:
        sources = kb.list_sources()
    except Exception as error:
        sources = {}
        st.warning(f"Could not list files: {error}")
    if not sources:
        st.caption("Nothing yet. Upload a file to get started.")
    for name, count in sources.items():
        left, right = st.columns([4, 1])
        left.write(f"**{name}**  \n{count} chunks")
        if right.button("Delete", key=f"delete-{name}"):
            ingest_contracts.remove_file(kb, name)
            st.toast(f"Deleted {name}. It may take a few seconds to disappear.")
            st.rerun()

    st.header("Settings")
    model = st.selectbox(
        "Model",
        ask_contracts.CHAT_MODELS,
        index=ask_contracts.CHAT_MODELS.index(ask_contracts.DEFAULT_MODEL),
        help="Set the list with OPENAI_MODELS and the default with OPENAI_MODEL in .env",
    )
    k = st.slider("Chunks to retrieve", 1, config.MAX_TOP_K, ask_contracts.DEFAULT_K)
    try:
        carriers = kb.list_carriers()
    except Exception as error:
        carriers = []
        st.warning(f"Could not list carriers: {error}")
    choice = st.selectbox(
        "Carrier",
        [ALL_DOCUMENTS, *carriers],
        key="carrier",
        help="Only search one carrier's contract. Other documents are excluded while a carrier is selected.",
    )
    carrier = None if choice == ALL_DOCUMENTS else choice
    if st.button("Clear chat"):
        st.session_state.messages = []
        st.rerun()


# ---------- chat ----------

def show_sources(sources: list[dict]) -> None:
    if not sources:
        return
    with st.expander(f"Sources ({len(sources)})"):
        for i, s in enumerate(sources, start=1):
            st.markdown(f"**[{i}] {s['where']}** · score {s['score']:.3f}")
            st.caption(s["text"])


if carrier:
    st.info(f"Searching only the {carrier} contract. Choose “{ALL_DOCUMENTS}” in the sidebar to search everything.")

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        show_sources(message.get("sources", []))

question = st.chat_input("Ask a question about your documents")
if question:
    history = list(st.session_state.messages)
    # The carrier is kept so later follow-ups know this question searched only one contract.
    st.session_state.messages.append({"role": "user", "content": question, "carrier": carrier})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        try:
            with st.spinner("Searching and thinking..."):
                answer = ask_contracts.answer_question(kb, get_llm(model), question, k, history, carrier=carrier)
        except Exception as error:
            text, sources = f"Something went wrong: {error}", []
            st.error(text)
        else:
            text = answer.text
            sources = [
                {"where": ask_contracts.describe_source(m), "score": m.score, "text": m.text} for m in answer.sources
            ]
            st.markdown(text)
            show_sources(sources)
    st.session_state.messages.append({"role": "assistant", "content": text, "sources": sources})
