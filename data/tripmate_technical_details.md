# TripMate AI — verified technical implementation notes

Source repository: https://github.com/RANGAM-JAGADESH/Tripmate-AI---A-multi-Agent-Travel-Planner-With-LangGraph
Branch inspected: main
Evidence reviewed: README.md, app.py, backend.py, tools/flight_tool.py, tools/tavily_tool.py.
These notes describe the inspected source code. They do not assume features that are not implemented.

## Project purpose and stack

TripMate AI accepts a natural-language travel request and returns flight information, hotel research, an itinerary, and a formatted final response. The inspected implementation uses Python, FastAPI, LangGraph, LangChain, Groq, AviationStack, Tavily, and PostgreSQL. Its frontend is served through FastAPI templates and static assets (Jinja2, HTML, CSS, and JavaScript).

## API entry point

- app.py creates the FastAPI application.
- GET / serves templates/index.html.
- GET /health returns a basic API health response.
- POST /api/travel accepts a JSON body with message and an optional thread_id.
- The endpoint trims and validates the message, calls run_travel_agent, and returns thread_id, answer, flight_results, hotel_results, itinerary, and llm_calls.
- An unhandled exception in the request path is logged with a traceback and returned as HTTP 500 with an error field.

## LangGraph architecture and state

backend.py defines TravelState with messages, user_query, flight_results, hotel_results, itinerary, and llm_calls. The messages field uses operator.add so message updates are accumulated.

The graph is a StateGraph with four nodes:
1. flight_agent
2. hotel_agent
3. itinerary_agent
4. final_agent

The edges are explicitly sequential:
START -> flight_agent -> hotel_agent -> itinerary_agent -> final_agent -> END.

There are no conditional edges in the inspected graph definition. The code does not show parallel agent execution. Each node receives the shared TravelState and returns updates to it.

## Agent responsibilities and external services

### Flight agent
- Calls search_flights(user_query) from tools/flight_tool.py.
- The flight tool parses city/country/IATA route mentions and resolves locations to airport IATA codes using airportsdata and pycountry.
- It calls the AviationStack flights endpoint with a 30-second request timeout and a limit capped at 100 (the agent uses the tool's default limit of 10).
- It formats returned airline, flight, status, departure, arrival, terminal, gate, schedule, and delay information.
- If the API key is missing, the HTTP request fails, JSON is invalid, the API returns an error, or no flight records are found, the tool returns a descriptive text message. No ticket prices are retrieved; the code notes that AviationStack provides flight status/live data rather than fares.
- The tool catches requests.exceptions.RequestException and JSON ValueError. This is error-to-message handling, not an automatic retry or alternate flight provider.

### Hotel agent
- Builds the search query "Best hotels for {user_query}".
- Calls tavily_search from tools/tavily_tool.py.
- tavily_search calls TavilyClient.search with max_results=5 and formats title, URL, and a content snippet (truncated to about 300 characters).
- The inspected Tavily tool has no explicit try/except, retry, or fallback provider.

### Itinerary agent
- Builds a prompt containing the original user query, flight results, and hotel results.
- Calls the configured Groq ChatGroq model through llm.invoke with a system instruction to act as an expert travel planner.
- Stores the model response content in itinerary.

### Final response agent
- Builds a second prompt containing the user request, flight results, hotel results, and itinerary.
- Calls the same Groq LLM with a system instruction to act as a professional travel booking assistant.
- Requests sections for trip summary, flight information, hotel suggestions, day-by-day itinerary, estimated budget, and final recommendations.
- The final answer is the last message in the graph result.

## Shared state and persistence

- run_travel_agent creates a thread ID when one is not supplied.
- It passes the thread ID through LangGraph config.configurable.thread_id.
- The graph is compiled with a LangGraph PostgresSaver checkpointer.
- The code opens a psycopg connection using DATABASE_URL, enables sslmode=require if not already present, creates the PostgresSaver, calls checkpointer.setup(), and compiles the graph with checkpointer=checkpointer.
- This configures LangGraph checkpoint persistence in PostgreSQL, keyed by thread ID. It is not accurate to say PostgreSQL automatically handles external API failures.

## Error handling: what is and is not implemented

Implemented in the inspected source:
- FastAPI validates the request body through Pydantic and rejects an empty message with HTTP 400.
- The API endpoint catches exceptions from the workflow call, logs a traceback, and returns HTTP 500.
- The AviationStack tool catches request exceptions and invalid JSON, and returns readable error text for missing API keys, provider errors, and empty results.
- The final prompt tells the LLM to clarify that live flight data may not include ticket prices.

Not found in the inspected source:
- No explicit retry policy for LangGraph nodes or external API calls.
- No fallback flight provider.
- No explicit fallback hotel provider or Tavily exception handling.
- No conditional routing to skip or replace a failed agent.
- No evidence that an external API failure is automatically recovered. The flight tool can return an error string and the workflow can continue with that string as input; Tavily exceptions can propagate to the API-level exception handler.
- No evidence of a custom LangGraph state-store implementation; the code uses the PostgresSaver checkpointer.

## Accurate interview answer guidance

When asked how TripMate AI handles failures, describe only the behavior above. For example: "The AviationStack integration catches request and JSON errors and converts them into readable flight-result messages. The FastAPI endpoint also catches unexpected workflow exceptions and returns HTTP 500. I have not implemented a general retry policy or alternate provider fallback in the inspected version yet."

When asked how agents communicate, explain that LangGraph passes a shared TravelState between sequential nodes. Flight and hotel nodes populate their result fields; the itinerary and final nodes read those fields and generate the responses.

When asked about PostgreSQL, explain that LangGraph's PostgresSaver checkpointer is configured with a thread_id so graph checkpoints can persist between invocations. Do not claim that it provides API retry or fault recovery.
