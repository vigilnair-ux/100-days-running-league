
import streamlit as st
import requests
import secrets
import time
import hmac
import hashlib
from urllib.parse import urlencode

st.set_page_config(
    page_title="100 Days Running League 2027",
    page_icon="🏃",
    layout="wide"
)

CLIENT_ID = st.secrets["STRAVA_CLIENT_ID"]
CLIENT_SECRET = st.secrets["STRAVA_CLIENT_SECRET"]
REDIRECT_URI = "https://100-days-running-league-2027.streamlit.app/"

def create_state():
    timestamp = str(int(time.time()))
    nonce = secrets.token_urlsafe(24)
    message = f"{timestamp}:{nonce}"
    signature = hmac.new(
        CLIENT_SECRET.encode(),
        message.encode(),
        hashlib.sha256
    ).hexdigest()
    return f"{message}:{signature}"

def verify_state(state):
    try:
        timestamp, nonce, signature = state.split(":")
        message = f"{timestamp}:{nonce}"

        expected = hmac.new(
            CLIENT_SECRET.encode(),
            message.encode(),
            hashlib.sha256
        ).hexdigest()

        valid_signature = hmac.compare_digest(
            signature, expected
        )
        valid_time = abs(time.time() - int(timestamp)) < 600

        return valid_signature and valid_time
    except (ValueError, TypeError):
        return False

st.title("🏃 100 Days Running League – 2027")
st.subheader("100 Days. 3 Sick Passes. One Challenge.")
st.write("3 January – 12 April 2027")

if "strava_token" not in st.session_state:
    st.session_state.strava_token = None

params = st.query_params
code = params.get("code")
returned_state = params.get("state")
error = params.get("error")

if error:
    st.error("Strava authorisation was cancelled or denied.")

elif code and not st.session_state.strava_token:

    if not verify_state(returned_state):
        st.error(
            "Security verification failed. "
            "Please start a fresh Strava connection."
        )
    else:
        try:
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
                st.session_state.strava_token = response.json()
                st.query_params.clear()
                st.rerun()
            else:
                st.error("Strava token exchange failed.")
                st.caption(response.text[:500])

        except requests.RequestException:
            st.error("Unable to contact Strava. Please retry.")

if st.session_state.strava_token:

    token = st.session_state.strava_token["access_token"]

    try:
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
            st.error("Unable to retrieve your Strava profile.")

    except requests.RequestException:
        st.error("Unable to contact Strava.")

else:
    state = create_state()

    auth_url = "https://www.strava.com/oauth/authorize?" + urlencode({
        "client_id": CLIENT_ID,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "approval_prompt": "auto",
        "scope": "read,activity:read_all",
        "state": state
    })

    st.link_button("Connect with Strava", auth_url)

st.divider()
st.header("🏆 Live Leaderboard")
st.info(
    "Leaderboard activation will follow participant registration "
    "and activity tracking."
)

st.caption("100 Days Running League | 2027")

