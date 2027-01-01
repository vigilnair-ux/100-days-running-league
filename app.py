
import streamlit as st
import requests
import secrets
from urllib.parse import urlencode

st.set_page_config(
    page_title="100 Days Running League 2027",
    page_icon="🏃",
    layout="wide"
)

CLIENT_ID = st.secrets["STRAVA_CLIENT_ID"]
CLIENT_SECRET = st.secrets["STRAVA_CLIENT_SECRET"]
REDIRECT_URI = "https://100-days-running-league-2027.streamlit.app/"

st.title("🏃 100 Days Running League – 2027")
st.subheader("100 Days. 3 Sick Passes. One Challenge.")

st.write("3 January – 12 April 2027")
st.write("Three missed days permitted. The fourth means disqualification.")

if "strava_token" not in st.session_state:
    st.session_state.strava_token = None

if "oauth_state" not in st.session_state:
    st.session_state.oauth_state = secrets.token_urlsafe(24)

# Handle Strava's return after authorisation
params = st.query_params
code = params.get("code")
returned_state = params.get("state")
error = params.get("error")

if error:
    st.error("Strava authorisation was not completed.")
elif code and not st.session_state.strava_token:
    if returned_state != st.session_state.oauth_state:
        st.error("Security verification failed. Please try connecting again.")
    else:
        response = requests.post(
            "https://www.strava.com/oauth/token",
            data={
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "code": code,
                "grant_type": "authorization_code"
            },
            timeout=30
        )

        if response.ok:
            token_data = response.json()
            st.session_state.strava_token = token_data

            st.query_params.clear()
            st.rerun()
        else:
            st.error("Strava connection failed. Please try again.")

if st.session_state.strava_token:
    token = st.session_state.strava_token["access_token"]

    athlete_response = requests.get(
        "https://www.strava.com/api/v3/athlete",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30
    )

    if athlete_response.ok:
        athlete = athlete_response.json()
        st.success("Strava connected successfully!")
        st.subheader(
            f"Welcome, {athlete.get('firstname', 'Runner')}!"
        )
        st.write("Your Strava account is authorised.")
    else:
        st.error("Could not retrieve your Strava profile.")

else:
    auth_url = "https://www.strava.com/oauth/authorize?" + urlencode({
        "client_id": CLIENT_ID,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "approval_prompt": "auto",
        "scope": "read,activity:read_all",
        "state": st.session_state.oauth_state
    })

    st.link_button("Connect with Strava", auth_url)

st.divider()
st.header("🏆 Live Leaderboard")
st.info("The leaderboard will be activated after participant registration and activity tracking are configured.")

st.caption("100 Days Running League | 2027")

