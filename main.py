# Entry point. Runs the orchestrator with a sample user goal.
from connector.orchestrator import run

if __name__ == "__main__":
    run("Find all in-progress Jira issues assigned to me")