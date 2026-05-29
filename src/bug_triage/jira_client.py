"""Create a new Jira ticket OR add a comment to an existing one."""

from __future__ import annotations

from dataclasses import dataclass

from atlassian import Jira


@dataclass(frozen=True)
class CreatedTicket:
    key: str
    url: str


def make_client(base_url: str, email: str, token: str) -> Jira:
    return Jira(url=base_url, username=email, password=token, cloud=True)


def create_bug_ticket(
    client: Jira,
    base_url: str,
    project_key: str,
    issue_type: str,
    summary: str,
    description: str,
) -> CreatedTicket:
    fields = {
        "project": {"key": project_key},
        "issuetype": {"name": issue_type},
        "summary": summary[:240],
        "description": description,
    }
    issue = client.create_issue(fields=fields)
    key = issue["key"]
    return CreatedTicket(key=key, url=f"{base_url.rstrip('/')}/browse/{key}")


def comment_on_ticket(client: Jira, key: str, body: str) -> None:
    client.issue_add_comment(key, body)
