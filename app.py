
import streamlit as st
import requests
import secrets
import time
import hmac
import hashlib

from urllib.parse import urlencode
from supabase import create_client

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="100 Days Running League 2027",
    page_icon="🏃",
    layout="wide"
)

CLIENT_ID = str(st.secrets["STRAVA_CLIENT_ID"])
CLIENT_SECRET = st.secrets["STRAVA_CLIENT_SECRET"]

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_SECRET_KEY"]

REDIRECT_URI = (
    "https://100-days-running-league-2027.streamlit.app/"
)

db = create_client(SUPABASE_URL, SUPABASE_KEY)


# --------------------------------------------------
# OAUTH SECURITY
# --------------------------------------------------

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

        valid_time = (
            abs(time.time() - int(timestamp)) < 600
        )

        return valid_signature and valid_time

    except (ValueError, TypeError):
        return False


# --------------------------------------------------
# SESSION
# --------------------------------------------------

if "registered_name" not in st.session_state:
    st.session_state.registered_name = None

if "strava_token" not in st.session_state:
    st.session_state.strava_token = None


# --------------------------------------------------
# DASHBOARD
# --------------------------------------------------

st.title("🏃 100 Days Running League – 2027")

st.subheader(
    "100 Days. 3 Sick Passes. One Challenge."
)

col1, col2, col3 = st.columns(3)

col1.metric("Challenge starts", "3 Jan 2027")
col2.metric("Challenge finishes", "12 Apr 2027")
col3.metric("Sick passes", "3 per runner")

st.divider()

st.header("Challenge Rules")

st.markdown("""
- Every participant connects their own Strava account.
- The challenge runs for 100 consecutive days.
- Every day without a recorded run uses one sick pass.
- Three missed days are permitted.
- The fourth missed day results in disqualification.
- Sick passes do not add running distance.
- Daily and cumulative distances will be tracked.
""")

st.divider()

st.header("Connect your Strava account")

st.write(
    "Connect your personal Strava account to register "
    "for the 100 Days Running League."
)


# --------------------------------------------------
# STRAVA CALLBACK
# --------------------------------------------------

params = st.query_params

code = params.get("code")
returned_state = params.get("state")
oauth_error = params.get("error")

if oauth_error:

    st.error(
        "Strava authorisation was cancelled or denied."
    )

    st.query_params.clear()

elif code and not st.session_state.registered_name:

    if not verify_state(returned_state):

        st.error(
            "Security verification failed. "
            "Please start a fresh connection."
        )

        st.query_params.clear()

    else:

        try:

            # Exchange authorisation code for tokens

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

                st.error("Strava token exchange failed.")

                st.code(
                    f"HTTP {token_response.status_code}: "
                    f"{token_response.text[:500]}"
                )

            else:

                token_data = token_response.json()

                access_token = token_data["access_token"]

                # Retrieve athlete profile

                athlete_response = requests.get(
                    "https://www.strava.com/api/v3/athlete",
                    headers={
                        "Authorization":
                        f"Bearer {access_token}"
                    },
                    timeout=30
                )

                if not athlete_response.ok:

                    st.error(
                        "Could not retrieve your Strava profile."
                    )

                    st.code(
                        f"HTTP {athlete_response.status_code}: "
                        f"{athlete_response.text[:500]}"
                    )

                else:

                    athlete = athlete_response.json()

                    athlete_id = athlete["id"]

                    athlete_name = (
                        athlete.get("firstname", "")
                        + " "
                        + athlete.get("lastname", "")
                    ).strip()

                    # Prepare database record

                    participant = {
                        "strava_athlete_id": athlete_id,
                        "athlete_name": athlete_name,
                        "access_token": token_data["access_token"],
                        "refresh_token": token_data["refresh_token"],
                        "token_expires_at": token_data["expires_at"]
                    }

                    # Save participant in Supabase

                    try:

                        db.table("participants").upsert(
                            participant,
                            on_conflict="strava_athlete_id"
                        ).execute()

                        st.session_state.registered_name = (
                            athlete_name
                        )

                        st.session_state.strava_token = (
                            token_data
                        )

                        st.query_params.clear()
                        st.rerun()

                    except Exception as db_error:

                        st.error(
                            "Strava connected, but database "
                            "registration failed."
                        )

                        st.write(
                            "Database error:",
                            type(db_error).__name__
                        )

                        st.code(str(db_error)[:1500])

        except requests.RequestException as request_error:

            st.error("Network communication failed.")

            st.code(str(request_error)[:1000])

        except Exception as general_error:

            st.error("Registration failed.")

            st.write(
                "Error type:",
                type(general_error).__name__
            )

            st.code(str(general_error)[:1500])


# --------------------------------------------------
# REGISTRATION STATUS
# --------------------------------------------------

if st.session_state.registered_name:

    st.success(
        f"Welcome {st.session_state.registered_name}!"
    )

    st.info(
        "Your Strava registration has been saved."
    )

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

    st.link_button(
        "Connect with Strava",
        auth_url
    )


# --------------------------------------------------
# PARTICIPANT LEADERBOARD
# --------------------------------------------------

st.divider()

st.header("🏆 Registered Participants")

try:

    result = (
        db.table("participants")
        .select(
            "athlete_name, sick_passes_used, disqualified"
        )
        .order("athlete_name")
        .execute()
    )

    if result.data:

        st.dataframe(
            [
                {
                    "Runner": p["athlete_name"],
                    "Sick Passes Used": p["sick_passes_used"],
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

except Exception as leaderboard_error:

    st.warning("Unable to load participant list.")

    st.code(str(leaderboard_error)[:1000])


st.divider()

st.caption(
    "100 Days Running League | 2027"
)

