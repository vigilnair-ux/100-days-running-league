import streamlit as st
from datetime import date

st.set_page_config(
    page_title="100 Days Running League 2027",
    page_icon="🏃",
    layout="wide"
)
st.title("🏃 100 Days Running League – 2027")
st.subheader("100 Days. 3 Sick Passes. One Challenge.")

start_date = date(2027, 1, 3)
end_date = date(2027, 4, 12)

col1, col2, col3 = st.columns(3)

with col1:
    st.metric("Challenge starts", "3 Jan 2027")

with col2:
    st.metric("Challenge finishes", "12 Apr 2027")
with col3:
    st.metric("Sick passes", "3 per runner")

st.divider()

st.header("Challenge Rules")

st.markdown("""
- Every participant connects their own Strava account.
- The challenge runs for 100 consecutive calendar days.
- Every day without a recorded run uses one sick pass.
- Three missed days are permitted.
- The fourth missed day results in disqualification.
- Sick passes do not add running distance.
- Daily and cumulative running distances will be tracked.
""")

st.divider()

st.header("🏆 Live Leaderboard")
st.info(
    "The leaderboard will appear here once Strava accounts "
    "are connected and activity tracking is activated."
)

st.header("Strava Integration")

st.warning(
    "Strava connection is not yet configured. "
   "Participant authorisation and automatic activity tracking "
    "will be added in the next stage."
)

st.caption("100 Days Running League | 2027")
