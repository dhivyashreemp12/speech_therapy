# Speech Therapy Rehabilitation Hub

A Streamlit-based application for speech therapy, powered by Google Gemini AI.

## Features
- **Patient Portal**: 
  - View assigned session plans.
  - Practice exercises (Reading, Repetition).
  - Record audio and get real-time AI feedback on Pronunciation, Fluency, and Pitch.
- **Therapist Portal**: 
  - Manage patients.
  - Generate AI-powered session plans based on clinical notes.
  - Approve and assign plans to patients.

## Setup & Running

1.  **Install Dependencies**:
    ```bash
    pip install -r requirements.txt
    ```

2.  **Configure API Key**:
    -   Rename `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml`.
    -   Add your Google Gemini API Key: `GEMINI_API_KEY = "your_key_here"`.

3.  **Run the App**:
    -   Double-click `run_app.bat` (Windows).
    -   OR run: `streamlit run app.py`

## Demo Credentials

| Role | Username | Password |
| :--- | :--- | :--- |
| **Therapist** | `therapist1` | `123` |
| **Patient** | `patient1` | `123` |

## Project Structure
- `app.py`: Main application entry point.
- `patient_view.py`: Patient dashboard UI.
- `therapist_view.py`: Therapist dashboard UI.
- `gemini_client.py`: Interface with Google Gemini API.
- `utils.py`: Mock database and utility functions.
