
import streamlit as st
import requests
import secrets
import time
import hmac
import hashlib
from urllib.parse import urlencode
from supabase import create_client

st.set_page_config(
    page_title="100 Days Running League 2027",
    page_icon="🏃",
    layout="wide"
)

# Secure configuration
CLIENT_ID = st.secrets["STRAVA_CLIENT_ID"]
CLIENT_SECRET = st.secrets["STRAVA_CLIENT_SECRET"]
SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_SECRET_KEY"]

REDIRECT_URI = "https://100-days-running-league-2027.streamlit.app/"

db = create_client(SUPABASE_URL, SUPABASE_KEY)


# OAuth security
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

        return (
            hmac.compare_digest(signature, expected)
            and abs(time.time() - int(timestamp)) < 600
        )
    except (ValueError, TypeError):
        return False


# Dashboard
st.title("🏃 100 Days Running League – 2027")
st.subheader("100 Days. 3 Sick Passes. One Challenge.")

c1, c2, c3 = st.columns(3)
c1.metric("Start", "3 Jan 2027")
c2.metric("Finish", "12 Apr 2027")
c3.metric("Sick passes", "3")

st.divider()

st.header("Connect your Strava account")

st.write(
    "Each participant must connect their own Strava account. "
    "Your running profile will be registered in the league database."
)

if "registered_name" not in st.session_state:
    st.session_state.registered_name = None

params = st.query_params
code = params.get("code")
returned_state = params.get("state")
oauth_error = params.get("error")

# Handle Strava callback
if oauth_error:
    st.error("Strava authorisation was cancelled or denied.")
    st.query_params.clear()

elif code and not st.session_state.registered_name:

    if not verify_state(returned_state):
        st.error("Security verification failed. Start a fresh connection.")
        st.query_params.clear()

    else:
        try:
            token_response = requests.post(
                "https://www.strava.com/oauth/token",
                data={
                    "client_id": CLIENT_ID,
                    "client_secret": CLIENT_SECRET,
                    "code": code,
                    "grant_type": "authorization_code"
                },
                timeout=30
            )

            if not token_response.ok:
                st.error("Strava token exchange failed. Please retry.")

            else:
                token_data = token_response.json()

                access_token = token_data["access_token"]

                athlete_response = requests.get(
                    "https://www.strava.com/api/v3/athlete",
                    headers={
                        "Authorization": f"Bearer {access_token}"
                    },
                    timeout=30
                )

                if athlete_response.ok:
                    athlete = athlete_response.json()

                    athlete_id = athlete["id"]
                    athlete_name = (
                        athlete.get("firstname", "")
                        + " "
                        + athlete.get("lastname", "")
                    ).strip()

                    # Save participant and tokens securely
                    participant = {
                        "strava_athlete_id": athlete_id,
                        "athlete_name": athlete_name,
                        "access_token": token_data["access_token"],
                        "refresh_token": token_data["refresh_token"],
                        "token_expires_at": token_data["expires_at"]
                    }

                    db.table("participants").upsert(
                        participant,
                        on_conflict="strava_athlete_id"
                    ).execute()

                    st.session_state.registered_name = athlete_name
                    st.query_params.clear()
                    st.rerun()

                else:
                    st.error("Could not retrieve your Strava profile.")

        except Exception as e:
    st.error("Registration failed. Technical details:")
    st.write("Error type:", type(e).__name__)
    st.code(str(e)[:1000])


# Registration confirmation
if st.session_state.registered_name:
    st.success(
        f"Welcome {st.session_state.registered_name}! "
        "Your registration has been saved."
    )
    st.info("Your Strava account is registered in the league database.")

else:
    state = create_state()

    auth_url = (
        "https://www.strava.com/oauth/authorize?"
        + urlencode({
            "client_id": CLIENT_ID,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "approval_prompt": "auto",
            "scope": "read,activity:read_all",
            "state": state
        })
    )

    st.link_button("Connect with Strava", auth_url)


st.divider()

st.header("🏆 League Leaderboard")

try:
    result = (
        db.table("participants")
        .select("athlete_name, sick_passes_used, disqualified")
        .order("athlete_name")
        .execute()
    )

    if result.data:
        st.dataframe(
            [
                {
                    "Runner": p["athlete_name"],
                    "Sick passes used": p["sick_passes_used"],
                    "Status": (
                        "Disqualified"
                        if p["disqualified"]
                        else "Registered"
                    )
                }
                for p in result.data
            ],
            use_container_width=True
        )
    else:
        st.info("No runners registered yet.")

except Exception:
    st.warning("Unable to load the participant list.")

st.caption("100 Days Running League | 2027")

