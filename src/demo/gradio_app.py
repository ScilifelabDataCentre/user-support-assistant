"""Gradio demo: a chat page for trying the user support assistant in the browser.

app.py mounts it on the FastAPI app at /demo, so it runs in the same process as the
API (one command: python main.py) and is served at http://127.0.0.1:8000/demo.

It answers with the same LLM chat service as POST /api/support/answer (ai_agents/llm_chat.py)
and the RAG graph built once at startup, so the demo shows exactly what the API returns:
the draft answer as the LLM writes it, then the final answer with its "Sources:" list.
Single-turn only: the page looks like a chat, but each question is answered on its own.
The RAG graph and POST /api/support/answer take one question and no chat history, so a
follow-up such as "What about Shiny?" is retrieved and answered without the earlier turns.

The demo is for local use only: it has no login, so it is off unless ENABLE_DEMO=true.
Other services call POST /api/support/answer, not Gradio's own API.
"""

import gradio as gr

from ai_agents.llm_chat import llm_chat_stream

# Questions shown under the chat box, to try with one click
EXAMPLES = [
    "How do I deploy a Streamlit app on SciLifeLab Serve?",
    "What are the resource limits for an app?",
    "How do I make my app private?",
]


def build_demo(app):
    """Build the Gradio chat page; it reads the RAG graph from app.state when a question
    comes in (app.py's lifespan creates it at startup, after this page is built)."""

    async def answer(message, history):
        """Answer the user's message, streamed: yield the draft answer as it grows, then
        the final answer, which already ends with its "Sources:" list."""
        # Single-turn: Gradio passes the earlier turns in history, but they are not used;
        # only this message goes to the RAG graph (see the module docstring).
        rag_graph = app.state.rag_graph
        # Saved in Postgres like the API's questions, without a ticket ID
        postgres_pool = app.state.postgres_pool
        draft = ""
        async for event, data in llm_chat_stream(rag_graph, message, postgres_pool):
            if event == "token":
                draft += data
                yield draft
            elif event == "done":
                yield data["answer"]

    demo = gr.ChatInterface(
        fn=answer,
        title="User Support Assistant",
        description="Ask a question about SciLifeLab Serve. Each question is answered on its own.",
        examples=EXAMPLES,
        analytics_enabled=False,
    )
    return demo
