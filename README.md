# Twiggy Genie — AI-Powered Food Ordering Assistant

Twiggy Genie is a food-ordering demo built with Python, FastAPI, and HTML, CSS, and JavaScript.

## Features

- Restaurant and menu discovery
- Add items to cart and view cart
- Preview and place orders
- Track and cancel orders
- Order confirmation flow
- Basic order lifecycle simulation

## Tech Stack
- Python
- FastAPI
- HTML
- CSS
- JavaScript
- Model Context Protocol (MCP)

## Current Status
The local REST-based ordering flow has been tested with sample restaurant data. MCP client integration, extended guardrail testing, evaluation, and production deployment require further validation.

## Future Improvements
- Expand restaurant and menu datasets
- Validate authenticated MCP integration
- Strengthen allergen, diet, and budget guardrails
- Add automated evaluation tests
- Deploy the application publicly
## Setup & Run
### Requirements
- Python 3.10 or later
- pip

## Installation
git clone https://github.com/susmipolisetti/twiggy-genie.git
cd twiggy-genie
pip install -r services/api/requirements.txt

## Run Backend
python -m uvicorn app.main:app --app-dir services/api --host 127.0.0.1 --port 8001

## Run Frontend
Open a separate terminal:
cd frontend
python -m http.server 3000

Open "http://127.0.0.1:3000" in your browser. Set the API Base URL to "http://127.0.0.1:8001".

## Run Tests
pytest tests/

## Environment & Authentication
- No test login credentials are provided.
- The application uses token-based authentication through its API.
- Do not commit ".env" files, passwords, or API secrets.
- Refer to ".env.example" if present.

## AI Usage Log
AI assistance was used for debugging support, documentation improvement, and development guidance. Project code was reviewed and tested locally by the developer.

## Current Limitations
- Uses sample restaurant data.
- Remote MCP client integration requires further validation.
- Production deployment and complete guardrail evaluation are pending.
