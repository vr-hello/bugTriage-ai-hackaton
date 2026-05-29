# Slack app setup (one-time, ~10 minutes)

The bug-triage Slack bot uses **Socket Mode** so it doesn't need a public
URL or any infrastructure — it makes an outbound websocket to Slack.

## 1. Create the app from the manifest

1. Go to https://api.slack.com/apps and click **Create New App** → **From an app manifest**.
2. Pick your workspace (e.g. `hellofresh.slack.com`).
3. Paste the contents of [`slack-app-manifest.yaml`](../slack-app-manifest.yaml) into the YAML tab.
4. Click **Create**.

The manifest configures everything the bot needs:
- Bot scopes: `chat:write`, `chat:write.public`, `channels:history`,
  `groups:history`, `files:read`, `app_mentions:read`
- Event subscriptions: `message.channels`, `message.groups`
- Interactivity: enabled (for buttons)
- Socket Mode: enabled

## 2. Generate the App-Level Token

1. In your new app's settings, go to **Settings → Basic Information**.
2. Scroll to **App-Level Tokens** and click **Generate Token and Scopes**.
3. Name it (e.g. `socket-mode`), add the `connections:write` scope, click **Generate**.
4. Copy the token (`xapp-…`). This is your `SLACK_APP_TOKEN`.

## 3. Install to workspace

1. Go to **Settings → Install App** → **Install to Workspace** → **Allow**.
2. Copy the **Bot User OAuth Token** (`xoxb-…`). This is your `SLACK_BOT_TOKEN`.

## 4. Find the channel ID and invite the bot

1. In Slack, right-click the channel where bug reports go → **Copy link**.
2. The last path segment is the channel ID (`C0XXXXXXXXX`). This is `SLACK_CHANNEL_ID`.
3. In the channel, type `/invite @bug-triage-bot`.

## 5. Put the tokens in `.env`

```env
SLACK_BOT_TOKEN=xoxb-…
SLACK_APP_TOKEN=xapp-…
SLACK_CHANNEL_ID=C0XXXXXXXXX
```

## 6. Run the bot

```bash
./scripts/run-slack-bot.sh
```

Or directly:

```bash
python -m bug_triage.slack_app
```

You should see:

```
… INFO bug-triage-slack: bug-triage-slack starting… channel=C0… provider=bedrock model=us.anthropic.claude-sonnet-4-5-…
… INFO slack_bolt.SocketModeHandler: Connecting to Slack…
… INFO slack_bolt.SocketModeHandler: ⚡️ Bolt app is running!
```

Now post a bug report in the configured channel and watch the bot reply
in-thread with either a "🔎 Looks like a duplicate" card or a
"📝 New bug — no similar found" card.

## How it works

```mermaid
sequenceDiagram
    actor User
    participant Slack
    participant Bot as bug-triage-slack
    participant Bedrock
    participant Jira

    User->>Slack: Posts bug (text + maybe screenshot)
    Slack->>Bot: message event (Socket Mode)
    Bot->>Bedrock: describe screenshot (if any)
    Bot->>Jira: fetch 30 most recent SNP bugs
    Bot->>Bedrock: rank similarity
    Bot->>Bedrock: draft new ticket
    Bot->>Slack: reply in thread (card with buttons)
    User->>Slack: clicks Link / Create button
    Slack->>Bot: action event
    alt Link button
        Bot->>Jira: comment on existing ticket
    else Create button
        Bot->>Jira: create new ticket
    end
    Bot->>Slack: chat_update — confirmation card
```

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `not_authed` / `invalid_auth` on startup | Wrong `SLACK_BOT_TOKEN` or `SLACK_APP_TOKEN` |
| Bot connects but never replies | Bot not invited to the channel, or wrong `SLACK_CHANNEL_ID` |
| Bot replies "Sorry, I lost the context" on button click | Bot was restarted between your message and the click — re-post the message |
| Bot replies but Jira ticket creation fails | `ATLASSIAN_API_TOKEN` lacks Jira project create permission, OR Jira Cloud requires ADF format for description |
| Duplicate replies, or replies in wrong channel | Multiple instances of the bot running with the same tokens — only run one |
