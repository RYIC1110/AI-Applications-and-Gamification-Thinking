# AI-Applications-and-Gamification-Thinking
AI Applications and Gamification Thinking final project
# Low-Carbon Commute Game 

An interactive web-based commuting game built with a **Flask** backend, a single-file **HTML/JS** frontend, **Google Maps** route/metrics integration (with offline fallback), and a local **Ollama** AI route advisor (`gemma3:27b` by default). Players balance travel time, cost, and estimated carbon emissions across scenarios (normal, rain, hurry) without a single "correct" answer.

## Features

- **Scenario-Based Commute Tasks**: Random origin/destination pairs in **Taipei** and **Tainan** with dynamic time limits, budgets, baseline carbon targets, and scenarios (`normal`, `rain`, `hurry`).
- **Multi-Modal Comparison**: Walk, Bike (YouBike), Transit, Bike + Transit, Scooter, and Taxi, plus a configurable max-walk distance slider and SVG balance radar chart.
- **Scoring & Progression**: Server-side evaluation (`/api/evaluate`) with local fallback, XP/leveling, new-mode exploration bonuses, 8 achievement badges, fog-of-war district unlocking (every 3 successes per city), and `localStorage` persistence.
- **AI Route Advisor (Non-Prescriptive)**:
  - Pre-choice comparison (`/api/advise`) explaining trade-offs without deciding for the player.
  - Post-choice feedback (`/api/feedback`) tailored to the settlement result.
  - Automatic fallback to deterministic template responses if Ollama is offline or times out.
- **Sustainability Framing**: Aligned with **UN SDG 11 (11.2)** and **SDG 13 (13.3)** using demo emission factors (`demo-2026.1`).

## Project Structure

```text
.
├── app.py          # Flask backend, scoring logic, Ollama integration, API routes
├── index.html      # Frontend UI, Google Maps loader, radar chart, save state
└── README.md
Prerequisites
Python 3.9+ (3.10+ recommended).
Ollama installed and running locally (default: http://localhost:11434).
Model pulled in Ollama (default in app.py: gemma3:27b):
ollama pull gemma3:27b
(Optional) Google Maps API Key with Directions / Maps JavaScript API enabled (if omitted or blocked, the app falls back to offline estimates).
Python Dependencies

From app.py, the third-party packages to install are:

flask
flask-cors
requests

(Standard library modules used: os.)

Install them with:

pip install flask flask-cors requests

Or create a requirements.txt:

flask
flask-cors
requests

and run:

pip install -r requirements.txt
Configuration (Environment Variables)

app.py reads the following optional environment variables:

Variable	Default	Description
OLLAMA_URL	http://localhost:11434	Base URL for the Ollama server (localhost / 127.0.0.1 fallback is handled automatically).
OLLAMA_MODEL	gemma3:27b	Target model name (prefix matching is attempted if exact tag differs).
OLLAMA_TIMEOUT	180	Request timeout in seconds (useful for initial 27B model load).

Frontend configuration in index.html:

GOOGLE_MAPS_API_KEY: Replace the hardcoded key with your own key and restrict HTTP referrers / APIs in Google Cloud Console.
How to Run
Start Ollama (if not already running as a service):
ollama serve
Verify the model is available:
ollama list
Start the Flask backend:
python app.py
Open http://localhost:5000 in your browser.
API Endpoints
GET / — Serves index.html.
GET /api/health — Checks backend status, Ollama reachability, and installed/resolved model info.
POST /api/evaluate — Calculates pass/fail status, score breakdown, and total points (calculate_score).
POST /api/advise — Generates pre-selection AI trade-off guidance (or template fallback).
POST /api/feedback — Generates post-selection AI feedback (or template fallback).
Notes & Limitations
Debug Mode: app.run(debug=True, port=5000) is intended for local development; use a WSGI server (e.g., Gunicorn/Waitress) and disable debug mode for production.
Emission Factors: Current CO₂e values in index.html are illustrative (EF_VERSION = "demo-2026.1"), not official inventories.
Prompt Language: SYSTEM_PROMPT in app.py instructs the AI advisor to respond in Traditional Chinese for university commuters.
