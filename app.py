# LexRAG-MY: ask one question at a time and get a verified answer with its sources.
# A sidebar switch flips between User (the plain page) and Developer (the same page plus the pipeline settings,
# fault injection, process stats and raw JSON output).
# Run from the project root with: streamlit run app.py

import html
import json
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import streamlit as st
from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))

DISCLAIMER = (
    "LexRAG-MY explains what the Employment Act 1955, the Consumer Protection Act 1999 and the "
    "Personal Data Protection Act 2010 state. It provides legal information, not legal advice, "
    "and does not consider your personal situation. Consult a lawyer for advice on your case."
)

# Settings start from main.py's CONFIG
from main import CONFIG as DEFAULTS, METHOD

# One highlight colour per answer marker, repeating after six
COLORS = ["#fff3a3","#c8f7c5", "#cfe3ff", "#ffd6e7", "#ffe0b3", "#e3d4ff"]


@st.cache_resource(show_spinner="Loading the indexes and models (Stage 0: first run only)...")
def load_pipeline():
    # Importing the scripts loads the indexes and models, so this runs once per server process
    start = time.perf_counter()
    import c5_verify
    return time.perf_counter() - start


def highlight(text, quotes):
    from c4_quote_match import locate_quote

    # Mark each quoted passage inside the full section text in its own colour, labelled with its marker number
    spans = sorted((*locate_quote(quote, text)[1:], n) for n, quote in quotes)
    parts = []
    pos = 0
    for start, end, n in spans:
        # Overlapping quotes: only mark the part not already marked
        start = max(start, pos)
        if start >= end:
            continue
        color = COLORS[(n - 1) % len(COLORS)]
        parts.append(html.escape(text[pos:start]))
        parts.append(f'<sup><b>[{n}]</b></sup><mark style="background-color: {color}; color: black">'
                     f'{html.escape(text[start:end])}</mark>')
        pos = end
    parts.append(html.escape(text[pos:]))
    return "".join(parts)


def sources_panel(result):
    from b1_bm25_only import get_chunk

    # Each cited section once, with every quoted passage from it highlighted
    st.markdown("**Sources**")
    groups = {}
    for i, s in enumerate(result["sentences"], start=1):
        groups.setdefault(s["cited_doc_id"], []).append((i, s["quote"]))
    for doc_id, quotes in groups.items():
        chunk = get_chunk(doc_id)
        numbers = ", ".join(str(n) for n, quote in quotes)
        with st.expander(f"[{numbers}] {chunk['act_name']}, section {chunk['section_number']}: {chunk['section_heading']}"):
            st.markdown(f'<div style="white-space: pre-wrap">{highlight(chunk["full_text"], quotes)}</div>',
                        unsafe_allow_html=True)


def run(controls=None, answer=None, answer_footer=None, after_answer=None):
    # User mode passes nothing. Developer mode passes all four to add its developer features:
    #   controls() -> (method, settings): sidebar controls, replacing main.py's METHOD and CONFIG
    #   answer(query, method, settings) -> (result, timings): runs the pipeline with live progress, replacing the spinner
    #   answer_footer(result, settings): drawn right under the answer text
    #   after_answer(result, timings, settings): drawn under the whole reply
    # Everything Streamlit draws is inside this function, so it redraws on every rerun
    st.set_page_config(page_title="LexRAG-MY")
    load_pipeline()

    from c5_verify import answer_query, format_answer

    st.title("LexRAG-MY")
    st.caption("Ask a question about Malaysian employment, consumer protection or personal data law.")
    st.info(DISCLAIMER)

    if controls:
        method, settings = controls()
    else:
        method, settings = METHOD, DEFAULTS

    # The key lets the sidebar example buttons put a question into the box
    query = st.chat_input("e.g. How much annual leave do I get after three years?", key="query")

    # One question at a time: no conversation history is kept
    if query:
        with st.chat_message("user"):
            st.write(query)

        with st.chat_message("assistant"):
            if answer:
                result, timings = answer(query, method, settings)
            else:
                with st.spinner("Finding the answer..."):
                    result = answer_query(query, method, settings)
                timings = []

            st.markdown(format_answer(result))
            if answer_footer:
                answer_footer(result, settings)

            if result["sentences"]:
                sources_panel(result)

        if after_answer:
            after_answer(result, timings, settings)

METHODS = ["full", "hybrid_no_rerank", "dense_only", "bm25_only"]

GENERATION_FAULTS = ["None", "Cut off", "No sentences"]
CHECK_FAULTS = ["None", "Provenance", "Quote match", "Support"]
FAULT_ATTEMPTS = ["First attempt only", "Retry only", "Both attempts"]
FAULT_SENTENCES = ["All sentences", "Sentence 1 only"]

# Example questions from the test set, grouped by question type (results/d1-d4, default settings).
# In-scope ones were verified on the first attempt with the full method, every sentence passed every check, they
# cite exactly their gold sections (faithfulness 1.0), and the answer has a heading with labelled points;
# out-of-scope ones were refused by all four methods
EXAMPLES = {
    "Exact term": [
        "What is the monetary limit on the jurisdiction of the Tribunal for Consumer Claims, and can the parties "
        "agree to let it hear a larger claim?",
        "On what grounds can the Commissioner revoke a data user's registration, and how long does the data user "
        "have to surrender the certificate of registration after revocation?",
        "Under section 12(2) of the Employment Act 1955, what is the minimum notice period for an employee who has "
        "been employed for three years if the contract has no written notice provision, and under section 13(1) can "
        "either party end the contract without serving that notice?",
    ],
    "Paraphrase": [
        "Can I insist that a shop gives me a receipt for what I bought?",
        "Can I tell a company to stop using personal data that I previously agreed to give them?",
    ],
    "Distractor": [
        "Is a shop allowed to advertise a product at a special price when it does not actually intend to sell it "
        "at that price?",
        "If a company refuses my request to correct my personal data, on what grounds can it refuse, and does it "
        "have to tell me why?",
    ],
    "Out of scope": [
        "What is the minimum monthly wage an employer in Malaysia must pay?",
        "What is the sales tax rate on a laptop I buy in a shop?",
    ],
}


def fill_query(question):
    # Puts the question in the chat box; it runs only when the user presses Enter
    st.session_state.query = question


def example_questions():
    # One collapsed dropdown per question type, so the sidebar stays short
    st.markdown("**Example questions**")
    for group, questions in EXAMPLES.items():
        with st.expander(group):
            for i, question in enumerate(questions):
                st.button(question, key=f"example_{group}_{i}", on_click=fill_query, args=(question,),
                          width="stretch")
    st.divider()


def controls():
    # Sidebar: retrieval method, pipeline settings, fault injection and load time.
    # Returns the method and settings to run with
    if "settings" not in st.session_state:
        st.session_state.settings = dict(DEFAULTS)
    with st.sidebar:
        method = st.selectbox("Retrieval method", METHODS, index=METHODS.index(METHOD))
        st.caption("full is the proposed system. The others are the baselines used in evaluation.")
        settings_form()
        st.session_state.faults = fault_form()
        # load_pipeline is cached, so this returns the time from the first load
        st.caption(f"Indexes and models loaded in {load_pipeline():.1f}s (once per server start).")
    return method, st.session_state.settings


def fault_form():
    # Force a pipeline step to fail. A forced step skips the API call it replaces; steps not forced still call it.
    # Options only appear when they have an effect; hidden ones keep their first value
    faults = {"generation": "None", "check": "None", "attempts": FAULT_ATTEMPTS[0], "sentences": FAULT_SENTENCES[0]}
    st.divider()
    if not st.toggle("Fault injection"):
        st.caption("Off: the pipeline runs exactly like User mode.")
        return faults

    faults["generation"] = st.selectbox("Generation fault", GENERATION_FAULTS,
                                        help="Cut off: as if max_tokens was hit on the request and on its schema "
                                             "resend, ending as generation_error. No sentences: the question is not "
                                             "covered, ending as insufficient_info. Neither one is retried.")
    faults["check"] = st.selectbox("Check fault", CHECK_FAULTS, help="The check fails, so the later checks are skipped.")
    if faults["generation"] != "None" or faults["check"] != "None":
        faults["attempts"] = st.selectbox("Apply to attempt", FAULT_ATTEMPTS)
    if faults["check"] != "None":
        faults["sentences"] = st.selectbox("Check fault applies to", FAULT_SENTENCES)
    return faults


def describe_faults(faults):
    # One line per active fault, for the developer panel and the JSON output
    lines = []
    if faults["generation"] != "None":
        lines.append(f"Generation: {faults['generation']} ({faults['attempts']})")
    if faults["check"] != "None":
        lines.append(f"Check: {faults['check']} ({faults['attempts']}, {faults['sentences']})")
    return lines


@contextmanager
def faults_injected(faults):
    # Swap c5_verify's step functions for versions that fail on purpose, and always put the real ones back.
    # This affects the whole server process while the run lasts, so use it on a local server only
    import c5_verify

    if not describe_faults(faults):
        yield
        return

    names = ["generate", "check_provenance", "locate_quote", "check_support"]
    real = {name: getattr(c5_verify, name) for name in names}
    # attempt: 1 for the first generation, 2 for the retry; sentence: which sentence verify() is checking
    state = {"attempt": 0, "sentence": 0}

    def attempt_applies():
        if faults["attempts"] == "Both attempts":
            return True
        if faults["attempts"] == "First attempt only":
            return state["attempt"] == 1
        return state["attempt"] == 2

    def check_applies(check):
        return (faults["check"] == check and attempt_applies()
                and (faults["sentences"] == "All sentences" or state["sentence"] == 1))

    def generate(query, context, config, feedback=None):
        state["attempt"] += 1
        state["sentence"] = 0
        if faults["generation"] == "Cut off" and attempt_applies():
            return {"status": "generation_error", "sentences": [], "not_covered": []}
        if faults["generation"] == "No sentences" and attempt_applies():
            return {"status": "insufficient_info", "sentences": [], "not_covered": [query]}
        return real["generate"](query, context, config, feedback=feedback)

    def check_provenance(sentence, retrieved_ids, expanded_ids):
        # verify() calls this first for every sentence, so it also counts the sentences
        state["sentence"] += 1
        if check_applies("Provenance"):
            return "not_provided"
        return real["check_provenance"](sentence, retrieved_ids, expanded_ids)

    def locate_quote(quote, text):
        if check_applies("Quote match"):
            return 0, 0, 0
        return real["locate_quote"](quote, text)

    def check_support(sentence, chunk, start, end, config):
        if check_applies("Support"):
            return "not_supported", "[forced] dev fault injection"
        return real["check_support"](sentence, chunk, start, end, config)

    fakes = {"generate": generate, "check_provenance": check_provenance,
             "locate_quote": locate_quote, "check_support": check_support}
    for name in names:
        setattr(c5_verify, name, fakes[name])
    try:
        yield
    finally:
        for name in names:
            setattr(c5_verify, name, real[name])


def answer_with_progress(query, method, settings):
    from c5_verify import answer_query

    # Show each pipeline phase as it runs, with the time it took
    timings = []
    with st.status("Starting...", expanded=True) as status:
        start = time.perf_counter()
        current = {"name": None, "start": start}
        # Finished phases collect in `done`; `live` under it shows the running phase and its timer
        done = st.container()
        live = st.empty()
        stop = threading.Event()

        def tick():
            # The pipeline blocks the script thread during API calls, so a second thread refreshes the timer.
            # It only rewrites the line inside the box: status.update() would collapse the box on every tick
            while not stop.wait(0.2):
                name, phase_start = current["name"], current["start"]
                if name:
                    now = time.perf_counter()
                    live.write(f"⏳ {name}: {now - phase_start:.1f}s (total {now - start:.1f}s)")

        def on_phase(name):
            now = time.perf_counter()
            if current["name"]:
                done.write(f"✓ {current['name']}: {now - current['start']:.2f}s")
                timings.append((current["name"], now - current["start"]))
            current["name"], current["start"] = name, now
            if name:
                live.write(f"⏳ {name}: 0.0s (total {now - start:.1f}s)")
                # update() without expanded collapses the box, so keep it open while running
                status.update(label=f"{name}...", expanded=True)

        ticker = threading.Thread(target=tick, daemon=True)
        add_script_run_ctx(ticker, get_script_run_ctx())
        ticker.start()
        try:
            faults = st.session_state.faults
            with faults_injected(faults):
                result = answer_query(query, method, settings, on_phase=on_phase)
            result["faults"] = describe_faults(faults)
        finally:
            # Stop the timer before the last update, so it cannot overwrite the final state
            stop.set()
            ticker.join()
        # Close the last phase
        on_phase(None)
        live.empty()
        status.update(label=f"Done in {time.perf_counter() - start:.1f}s", state="complete", expanded=False)
    return result, timings


def status_line(result, settings):
    from c0_token_usage import usage_cost

    tokens = result["usage"]
    st.caption(f"Status: {result['status']} · Tokens: {tokens['input_tokens']:,} input / "
               f"{tokens['output_tokens']:,} output · Cost: ${usage_cost(tokens, settings):.4f}")


def settings_form():
    # Saved settings last for this browser session
    s = st.session_state.settings
    with st.form("settings_form"):
        st.markdown("**Retrieval**")
        top_k = st.number_input("TOP_K: sections passed to the model", 1, 20, s["top_k"])
        retriever_k = st.number_input("RETRIEVER_K: BM25/dense depth before fusion", 1, 100, s["retriever_k"],
                                      help="hybrid_no_rerank and full only.")
        candidate_k = st.number_input("CANDIDATE_K: fused results sent to the reranker", 1, 100, s["candidate_k"],
                                      help="full only. Lower is faster but may reduce accuracy.")
        max_expansion = st.number_input("MAX_EXPANSION: cross-referenced sections added", 0, 10, s["max_expansion"])
        rrf_k = st.number_input("RRF_K: rank fusion constant", 1, 200, s["rrf_k"],
                                help="hybrid_no_rerank and full only.")

        st.markdown("**Generation**")
        generation_max_tokens = st.number_input("Max tokens", 256, 16000, s["generation_max_tokens"], step=256)
        generation_temperature = st.slider("Temperature", 0.0, 1.0, float(s["generation_temperature"]), 0.1)

        st.markdown("**Verification**")
        fuzzy_threshold = st.slider("FUZZY_THRESHOLD: quote match similarity", 0, 100, s["fuzzy_threshold"])
        judge_max_tokens = st.number_input("Judge max tokens", 128, 4096, s["judge_max_tokens"], step=128)
        judge_temperature = st.slider("Judge temperature", 0.0, 1.0, float(s["judge_temperature"]), 0.1)

        saved = st.form_submit_button("Save", type="primary")

    if saved:
        # The model and its prices are fixed, so they are kept from the current settings
        st.session_state.settings = {
            **s, "top_k": top_k, "retriever_k": retriever_k, "candidate_k": candidate_k, "max_expansion": max_expansion,
            "rrf_k": rrf_k, "generation_max_tokens": generation_max_tokens,
            "generation_temperature": generation_temperature,
            "fuzzy_threshold": fuzzy_threshold, "judge_max_tokens": judge_max_tokens,
            "judge_temperature": judge_temperature,
        }
        st.success("Settings saved.")
        if candidate_k < top_k:
            st.warning("CANDIDATE_K is below TOP_K, so full returns only CANDIDATE_K sections.")
    if st.button("Reset to defaults"):
        st.session_state.settings = dict(DEFAULTS)
        st.rerun()


def developer_panel(result, timings, settings):
    # A drawer pinned to the top right of the window, like a second sidebar: a "Developer" tab that opens into
    # the stats when clicked. Opening and closing happen in the browser, so the answer is not rerun.
    # Streamlit's expander marks its body inert while closed, which the CSS uses to widen the drawer when open
    background = "#262730" if st.context.theme.type == "dark" else "#f0f2f6"
    st.html(f"""<style>
        .st-key-dev_panel {{
            position: fixed; top: 4rem; right: 1rem; z-index: 999990;
            width: 12rem; max-height: calc(100vh - 11rem); overflow-y: auto;
            background-color: {background}; border-radius: 0.5rem;
            box-shadow: 0 2px 12px rgba(0, 0, 0, 0.25);
        }}
        .st-key-dev_panel:has([data-testid="stExpanderDetails"]:not([inert])) {{
            width: min(36rem, 45vw);
        }}
    </style>""")
    with st.container(key="dev_panel"), st.expander("Developer", icon=":material/monitoring:"):
        developer_stats(result, timings, settings)


def developer_stats(result, timings, settings):
    from b1_bm25_only import get_chunk
    from c0_token_usage import usage_cost

    if result["faults"]:
        st.warning("Fault injection active: " + "; ".join(result["faults"]))
    stats_tab, json_tab = st.tabs(["Process stats", "JSON"])

    with stats_tab:
        st.markdown("**Timing**")
        st.dataframe([{"Phase": name, "Seconds": round(seconds, 3)} for name, seconds in timings], hide_index=True)

        st.markdown("**Tokens**")
        usage = result["usage"]
        rows = []
        for label, counts in [("Generation", usage["generation"]), ("Judge", usage["judge"]), ("Total", usage)]:
            rows.append({"Calls": label, "Input": counts["input_tokens"], "Output": counts["output_tokens"],
                         "Cost (USD)": round(usage_cost(counts, settings), 5)})
        st.dataframe(rows, hide_index=True)

        st.markdown(f"**Retrieved ({result['method']})**")
        st.dataframe([{"Rank": rank, "doc_id": doc_id, "Score": round(float(score), 4),
                       "Heading": get_chunk(doc_id)["section_heading"]}
                      for rank, (doc_id, score) in enumerate(result["retrieved"], start=1)], hide_index=True)

        if result["expanded"]:
            st.markdown("**Added by cross-reference expansion**")
            st.dataframe([{"doc_id": doc_id, "Referred to by": referred_by,
                           "Heading": get_chunk(doc_id)["section_heading"]}
                          for doc_id, referred_by in result["expanded"]], hide_index=True)

        for attempt in result["attempts"]:
            prompt = "stricter" if attempt["strict"] else "initial"
            st.markdown(f"**Attempt ({prompt} prompt): {attempt['status']}**")
            if attempt["checks"]:
                st.dataframe([{"#": i, "Passed": row["passed"], "Provenance": row["provenance"],
                               "Quote match": row["quote_match"], "Support": row["support"],
                               "Reason": row["reason"], "Sentence": row["sentence"]["text"]}
                              for i, row in enumerate(attempt["checks"], start=1)], hide_index=True)
            if attempt["not_covered"]:
                st.caption("Not covered: " + "; ".join(attempt["not_covered"]))

    with json_tab:
        # Retriever scores can be numpy floats, which json cannot write directly
        data = json.dumps({"settings": settings, "timings": timings, "result": result},
                          indent=2, default=float, ensure_ascii=False)
        st.download_button("Download JSON", data, file_name="lexrag_result.json", mime="application/json",
                           on_click="ignore")
        st.json(data, expanded=2)


# User shows the plain page; Developer adds the developer features to it
with st.sidebar:
    mode = st.radio("Mode", ["User", "Developer"], horizontal=True)
    example_questions()

if mode == "Developer":
    run(controls=controls, answer=answer_with_progress, answer_footer=status_line, after_answer=developer_panel)
else:
    run()
