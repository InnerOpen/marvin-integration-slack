"""Slack provider — post messages to a channel via an incoming webhook.

The provider knows the webhook base URL, so the credential is just the *token* — the
``T00000000/B00000000/XXXX`` path, the same value Apprise uses as ``slack://<token>``.
A full ``https://hooks.slack.com/services/...`` URL is accepted too.
"""

from marvin_integration_sdk import (
    CATEGORY_NOTIFY,
    ContentBlueprint,
    CredentialField,
    IntegrationContext,
    IntegrationProvider,
    ProviderAction,
    WorkflowRecipe,
    register_provider,
)

_BASE = "https://hooks.slack.com/services/"


def _webhook_url(secret: str) -> str:
    """Normalize whatever the user pasted into a full webhook URL.

    Accepts the bare token (``T.../B.../C``), an Apprise-style ``slack://T.../B.../C``,
    or the full ``https://hooks.slack.com/...`` URL.
    """
    s = secret.strip()
    s = s.removeprefix("slack://")
    if s.startswith(("http://", "https://")):
        return s
    return _BASE + s.lstrip("/")


def _looks_like_webhook(url: str) -> bool:
    if not url.startswith("https://hooks.slack.com/services/"):
        return False
    tail = url.split("hooks.slack.com/services/", 1)[-1]
    return len([part for part in tail.split("/") if part]) >= 3


@register_provider
class SlackProvider(IntegrationProvider):
    slug = "slack"
    name = "Slack"
    description = "Post messages to a Slack channel via an incoming webhook."
    category = CATEGORY_NOTIFY
    icon = "💬"
    logo = "logo.svg"  # the Slack mark, shown instead of the emoji

    credentials = (
        CredentialField(
            key="webhook_token",
            label="Webhook Token",
            help="The token part of a Slack incoming webhook — T00000000/B00000000/XXXX "
            "(the same value Apprise uses as slack://<token>). A full https://hooks.slack.com/… URL also works.",
        ),
    )
    # --- what this needs to actually do anything ---
    #
    # A webhook on its own posts nothing: something has to decide when to send. Declaring the
    # connection means Marvin can offer it on the integration's card instead of every workspace
    # wiring the same thing by hand. It is created switched off — applying gives you the wiring,
    # turning it on is a deliberate second act.
    content = (
        ContentBlueprint(
            kind="event_subscription",
            slug="announce-published-entries",
            name="Announce published entries",
            description="Post to Slack whenever an entry is published. Created disabled; edit the message, then enable.",
            payload={
                "event_type": "entry_published",
                "action": "send_message",
                "args": {"text": "New: {{entryTitle}}"},
            },
        ),
    )

    # What Marvin learns about Slack (SDK 0.9.0): a how-to its agents read when building workflows here, and a
    # ready-made workflow in the Workflow Library, offered once Slack is connected.
    guide = "guide.md"
    recipes = (
        WorkflowRecipe(
            id="announce-entry-type",
            title="Announce published entries",
            outcome="Each published entry of one type is posted to the Slack channel, with its title and link.",
            category="Notifications",
            tags=("announce", "publishing"),
            definition={
                "trigger": {"type": "event", "event": "entry_published"},
                "conditions": [{"field": "entry.entry_type", "op": "eq", "value": "{{entry_type}}"}],
                "actions": [
                    {
                        "kind": "integration",
                        "integration": "{{slack_integration}}",
                        "action": "send_message",
                        "args": {"title": "{{heading}}", "body": "${entry.title}\n${entry.url}"},
                    }
                ],
            },
            variables={
                "entry_type": {"type": "entry_type_slug", "description": "Which entries to announce when they are published.", "example": "post"},
                "slack_integration": {
                    "type": "integration_slug",
                    "description": "The Slack connection (its channel) to post to.",
                    "example": "slack",
                },
                "heading": {"type": "text", "description": "Shown in bold above the entry's title and link.", "example": "New on the site"},
            },
            side_effects=({"kind": "external_post", "description": "Posts a message to the Slack channel."},),
        ),
    )

    actions = (
        ProviderAction(
            key="send_message",
            label="Send message",
            description="Post a message to the channel wired to this webhook.",
            # The standard notification capability: a workflow (or recipe) that asks for "notify" with a title and
            # body can send through Slack as well as Apprise. `text` stays the plain way to post.
            capability="notify",
            input_schema={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "title": "Message"},
                    "title": {"type": "string", "title": "Title", "description": "Shown in bold above the body."},
                    "body": {"type": "string", "title": "Body"},
                },
                "additionalProperties": False,
            },
            output_schema={"type": "object", "properties": {"sent": {"type": "boolean"}, "status_code": {"type": "integer"}}},
        ),
    )

    def check(self, ctx: IntegrationContext) -> tuple[str, str | None]:
        if not ctx.secret:
            return ("unconfigured", "Missing webhook token.")
        if not _looks_like_webhook(_webhook_url(ctx.secret)):
            return ("error", "Expected a Slack webhook token like T00000000/B00000000/XXXXXXXX (or the full URL).")
        return ("ok", None)

    def run_action(self, key: str, args: dict, ctx: IntegrationContext) -> dict:
        if key != "send_message":
            raise NotImplementedError(f"slack has no action '{key}'")
        if not ctx.secret:
            raise ValueError("No webhook token configured.")
        text = _message(args or {})
        if not text:
            raise ValueError("A message is required: 'text', or a 'body' (with an optional 'title').")

        try:
            resp = ctx.http.post(_webhook_url(ctx.secret), json={"text": text})
        except Exception as e:
            ctx.logger.warning(f"[slack] webhook unreachable: {e}")
            raise ValueError(f"Slack webhook unreachable: {e}") from e

        if not resp.ok:
            raise ValueError(f"Slack returned HTTP {resp.status_code}: {resp.text[:200]}")
        return {"sent": True, "status_code": resp.status_code}


def _message(args: dict) -> str:
    """The text to post: the message (`text`, or the notify capability's `body`), under its `title` in bold when one
    is given — Marvin's alert routing sends `title` + `text`, a notify step `title` + `body`."""
    title = str(args.get("title") or "").strip()
    body = str(args.get("text") or args.get("body") or "").strip()
    if title and body:
        return f"*{title}*\n{body}"
    return body or title
