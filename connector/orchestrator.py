import os
import anthropic

client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

def run(user_goal: str) -> str:
    print(f"[orchestrator] Goal received: {user_goal}")

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1000,
        system="""You are a Jira assistant. Given a user goal, reason about 
what Jira information you would need to fulfill it and describe 
what API calls you would make.""",
        messages=[
            {"role": "user", "content": user_goal}
        ]
    )

    result = response.content[0].text
    print(f"[orchestrator] Claude response:\n{result}")
    return result