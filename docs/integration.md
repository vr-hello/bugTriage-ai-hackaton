# Integration guide

What credentials and configuration you need to run the bug-triage bot, and how to publish it to Slack.

## Required keys, by component

The bot has 3 external dependencies. Two are required (LLM, Jira); Slack is optional (only needed for the Slack listener; the CLI works without it).

### 1. LLM provider — pick one

#### Option A: AWS Bedrock (recommended)

| Var | Where to get it |
|---|---|
| `AWS_REGION` | A region where your account has Bedrock + Claude access (e.g. `eu-west-1`, `us-east-1`) |
| AWS credentials | **Not in `.env`.** Picked up from the standard boto3 chain: env vars (`AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`/`AWS_SESSION_TOKEN`), `~/.aws/credentials`, `AWS_PROFILE`, or IAM role. SSO works via `aws sso login --profile <name>`. |
| `ANTHROPIC_MODEL` | A model id active in your `AWS_REGION`. List with: `aws bedrock list-inference-profiles --region <region>` |

In `.env`:
```env
LLM_PROVIDER=bedrock
AWS_REGION=eu-west-1
ANTHROPIC_MODEL=eu.anthropic.claude-sonnet-4-5-20250929-v1:0
```

Then auth in your shell:
```bash
aws sso login --profile <your-profile>
export AWS_PROFILE=<your-profile>
```

**Model id rules:**
- `eu.anthropic.…` → only resolves in EU regions (`eu-west-1`, `eu-central-1`).
- `us.anthropic.…` → only resolves in US regions (`us-east-1`, `us-west-2`).
- `global.anthropic.…` → routes globally; pick if you don't need data residency.
- Mismatching prefix and region returns `BadRequestError: model identifier is invalid`.

#### Option B: Anthropic API (direct)

| Var | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | https://console.anthropic.com → API Keys |
| `ANTHROPIC_MODEL` | Optional; default `claude-sonnet-4-5` |

In `.env`:
```env
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
```

### 2. Atlassian (Jira) — required

| Var | Value |
|---|---|
| `ATLASSIAN_BASE_URL` | `https://hellofresh.atlassian.net` (or your tenant) |
| `ATLASSIAN_USER_EMAIL` | Your Atlassian account email |
| `ATLASSIAN_API_TOKEN` | Generated at https://id.atlassian.com/manage-profile/security/api-tokens — click **Create API token**, give it a label, copy the value (only shown once) |
| `JIRA_PROJECT_KEY` | Default `SNP`. The project the bot writes new tickets into and reads recent bugs from. |
| `JIRA_ISSUE_TYPE` | Default `Bug`. Must exist in the target project. |

The Atlassian token has the same permissions as your account — make sure your account has **read** access to `JIRA_PROJECT_KEY` for the search step, and **create issue** + **add comment** permissions for the `--create` / `--link` actions.

### 3. Slack — optional, only for `slack_app.py`

The CLI doesn't use these. Skip this section if you only run `python -m bug_triage.cli`.

| Var | Format | Where to get it |
|---|---|---|
| `SLACK_BOT_TOKEN` | `xoxb-…` | After installing your app to a workspace |
| `SLACK_APP_TOKEN` | `xapp-…` | App-level token for Socket Mode, scope `connections:write` |
| `SLACK_CHANNEL_ID` | `C0XXXXXXXXX` | Right-click channel → Copy link → last path segment |
| `SLACK_TRIGGER_KEYWORDS` | optional CSV | Limits the bot to messages containing at least one keyword (e.g. `bug,broken,error,500`). Empty = trigger on every message. |

How to get all three is in [`slack-setup.md`](slack-setup.md).

### 4. Tuning — optional

| Var | Default | What it controls |
|---|---|---|
| `SIMILARITY_THRESHOLD` | `0.70` | Score at or above which the bot says "this is a duplicate". Lower → more aggressive matching. Tune on real cases. |
| `RECENT_BUGS_LIMIT` | `30` | How many recent bugs to fetch and rank against. More = better recall, slower + more expensive LLM call. |
| `FLOW_DOC_PAGE_ID` | (empty) | Optional Confluence page id. If set, fetched once at startup and added as context to the analyzer prompt. Currently only wired for the CLI; unused if empty. |

## Putting it all together

```bash
cd bugTriageAnalyzer
cp .env.example .env
# Edit .env with the values from sections 1-3 above
```

Then verify before doing anything else:

```bash
./scripts/check.sh
```

Expected output:
```
1/3  Loading config...
     provider=bedrock  model=eu.anthropic.claude-sonnet-4-5-20250929-v1:0
     aws_region=eu-west-1  jira_project=SNP  threshold=0.7
2/3  Checking Jira authentication...
     authenticated as you@hellofresh.com (Your Name)
3/3  Checking Bedrock invoke (1 small ping)...
     model replied: 'OK'

✅ All checks passed.
```

## Publishing to Slack

The bot can run as a Socket Mode listener in any Slack workspace where you have permission to install apps.

### Workspace choice

| Workspace | Pros | Cons |
|---|---|---|
| **HelloFresh** | Real users, real channels | Apps require admin approval (slow, unpredictable) |
| **Personal sandbox** (free Slack workspace) | Instant install, you're admin | Synthetic users, demo only |

For a hackathon, the sandbox path is faster. For production rollout, get the HelloFresh app approved.

### Steps

1. **Create the app from the manifest** at https://api.slack.com/apps → **Create New App** → **From an app manifest** → paste [`slack-app-manifest.yaml`](../slack-app-manifest.yaml) from the repo root.

   The manifest pre-configures:
   - Bot scopes: `chat:write`, `chat:write.public`, `channels:history`, `groups:history`, `files:read`, `app_mentions:read`
   - Event subscriptions: `message.channels`, `message.groups`
   - Interactivity: enabled (for buttons)
   - Socket Mode: enabled

2. **Generate `SLACK_APP_TOKEN`** — Settings → Basic Information → App-Level Tokens → Generate Token and Scopes → name it, add `connections:write`, copy the `xapp-…` token.

3. **Install to workspace** — Settings → Install App → Install to Workspace → Allow. Copy the Bot User OAuth Token (`xoxb-…`).

   - On HelloFresh, this step submits an admin approval request instead. Wait for an admin to approve.

4. **Invite the bot to the channel** — `/invite @bug-triage-bot` in the target channel.

5. **Find the channel ID** — right-click the channel → Copy link → last path segment is `C0XXXXXXXXX`.

6. **Update `.env`** with the 3 Slack vars.

7. **Run** the listener:
   ```bash
   ./scripts/run-slack-bot.sh
   ```

   You should see:
   ```
   ⚡️ Bolt app is running!
   ```

   Now post a bug in the channel; the bot replies in-thread with a card.

### Switching workspaces

The bot is workspace-agnostic — only the 3 `SLACK_*` env vars change. To move from sandbox to production:

1. Create the app in the new workspace (same manifest).
2. Get the new `xoxb-…`, `xapp-…`, and channel id.
3. Replace those 3 values in `.env`.
4. Restart the bot. Done.

## Production-ish deployment notes

For anything beyond a hackathon you'd want:

| Concern | Hackathon | Production |
|---|---|---|
| Where the bot runs | Local machine | A small container (ECS Fargate / Cloud Run / k8s) |
| Pending-interactions cache | In-process `dict` | Redis with TTL or DynamoDB |
| Jira description format | Plain text (works on most Cloud tenants) | ADF format if your tenant requires it |
| Secrets | `.env` file | AWS Secrets Manager / SSM Parameter Store |
| LLM credentials | SSO + `AWS_PROFILE` | IAM role on the container |
| Logging | stdout + tail | Structured logs to CloudWatch / Datadog |
| Cost guardrails | None | Daily budget alerts on Bedrock spend |
| Eval suite | Manual `-v` runs | Cron-driven test of N historical reports against expected matches |

The repo's structure makes most of these straightforward to add — the modules are already cleanly separated. The biggest lift would be moving the in-memory cache to Redis (~30 lines).

## Security notes

- **`.env` is gitignored.** Never commit real tokens.
- **`SLACK_BOT_TOKEN`** can post as the bot in any channel it's been invited to. Treat it as a secret.
- **`ATLASSIAN_API_TOKEN`** has full access of your Atlassian account. If your account is an admin, the bot is too. Consider a service account with only the projects it needs.
- **AWS credentials** for Bedrock should be scoped to `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` for the specific model ARNs you use. No data access required.
- **Jira webhook validation:** N/A — we don't accept webhooks from Jira (we only call out to it).
- **Slack signature verification:** handled automatically by `slack-bolt` for HTTP mode; for Socket Mode it's not applicable (the connection is outbound and authenticated by the app token).
