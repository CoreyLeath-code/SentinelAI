import os
import time

import httpx
import streamlit as st

st.set_page_config(
    page_title="Sentinel AI Dashboard",
    layout="wide"
)

st.title("🛡️ Sentinel AI — Live Inference Dashboard")

# This standalone dashboard talks only to the local inference service.
# Never accept a destination URL from a browser or follow redirects.
st.caption("FastAPI inference endpoint: http://127.0.0.1:8000/infer")

prompt = st.text_area(
    "Enter Prompt",
    "Explain transformer attention in simple terms.",
    max_chars=4000,
)

if st.button("Run Inference"):
    token = os.getenv("API_BEARER_TOKEN")
    if not token:
        st.error("Inference authentication is not configured.")
    elif not prompt.strip():
        st.error("Enter a prompt before running inference.")
    else:
        with st.spinner("Running LLM inference..."):
            start = time.monotonic()
            try:
                # Do not use environment-configured HTTP proxies or redirects.
                with httpx.Client(
                    timeout=30.0, follow_redirects=False, trust_env=False
                ) as client:
                    response = client.post(
                        "http://127.0.0.1:8000/infer",
                        json={"prompt": prompt},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                response.raise_for_status()
                result = response.json()["response"]
                if not isinstance(result, str):
                    raise ValueError("Invalid inference response")
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                st.error("Inference failed")
            else:
                latency = time.monotonic() - start
                st.success("Inference Complete")
                st.markdown("### Model Output")
                st.write(result)
                st.metric("Latency (seconds)", round(latency, 2))

st.divider()

st.subheader("📊 System Status")
st.info("Inference dashboard • Local API connection")
