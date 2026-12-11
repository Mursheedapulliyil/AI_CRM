"""One real call to the configured model, to check the key and model work. Costs a fraction of a cent.

Run from the backend folder:   python -m scripts.try_llm

It reads LLM_PROVIDER / LLM_API_KEY / LLM_MODEL from backend/.env (or the environment). It never prints the key.
It does not touch the database: it sends one tool-using question and prints what the model decided.
"""
from app.ai.llm_client import get_llm_client
from app.ai.prompts.system_prompt import SYSTEM_PROMPT
from app.ai.tools.definitions import tool_schemas
from app.core.config import settings


def main() -> None:
    print(f"provider={settings.llm_provider}  model={settings.llm_model or '(default)'}  key set={bool(settings.llm_api_key.strip())}")
    llm = get_llm_client()
    reply = llm.generate(SYSTEM_PROMPT, [{"role": "user", "content": "Do you have any laptops under 1500?"}], tool_schemas())
    print("model text      :", reply.text)
    print("model tool calls:", [(c.name, c.arguments) for c in reply.tool_calls])
    if reply.tool_calls:
        print("OK: the model chose to call a tool (expected: search_products).")
    elif reply.text:
        print("OK: the model answered in text. (It would normally search first; watch this in prompt tuning.)")


if __name__ == "__main__":
    main()
