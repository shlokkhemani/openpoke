# OpenPoke 🌴

OpenPoke is a simplified, open-source take on [Interaction Company’s](https://interaction.co/about) [Poke](https://poke.com/) assistant—built to show how a multi-agent orchestration stack can feel genuinely useful. It keeps the handful of things Poke is great at (email triage, reminders, and persistent agents) while staying easy to spin up locally.

- Multi-agent FastAPI backend that mirrors Poke's interaction/execution split, powered by [OpenRouter](https://openrouter.ai/).
- Gmail tooling via [Composio](https://composio.dev/) for drafting/replying/forwarding without leaving chat.
- Trigger scheduler and background watchers for reminders and "important email" alerts.
- Next.js web UI that proxies everything through the shared `.env`, so plugging in API keys is the only setup.

## Agent overload in this fork

The interaction agent used to see the full saved roster on every turn. This fork shows up to five candidate workers and can retrieve their earlier reports. At 500 workers, an earlier comparison measured 65.5% fewer router input tokens and 49/60 strict routing passes, compared with 56/60 for the full roster. [Routing comparison](experiments/006-worker-shortlist/001-repeats/README.md)

The router now submits worker assignments as an explicit turn action. The worker records when execution begins. A separate end-to-end evaluator observes which workers actually ran, what happened to stored reminders and reviewed drafts, and what the user heard. [Dispatch tests and results](experiments/010-dispatch-outcomes/README.md)

In a matched comparison at 10 and 500 workers, the history-search router achieved the requested execution outcome on 60/66 primary trials at each size. On a separate challenge, archived workers crowded out the owner of an active reminder. Correct execution fell from 6/6 to 0/6. [Roster-size experiment and traces](experiments/010-dispatch-outcomes/001-roster-scale/README.md)

The current router can also find a reminder or displayed draft in OpenPoke's own records and put its owning worker in the shortlist. A paired experiment switches that lookup on and off while keeping the model and dispatcher fixed. [Ownership lookup and execution results](experiments/010-dispatch-outcomes/003-ownership/README.md)

For independent work, the router can give a new worker a descriptive name and continue from a progress update to dispatch. At 500 saved workers, a weekly reminder request improved from 0/6 to 6/6 verified schedules. Original OpenPoke also completed it 6/6. [New-work execution comparison](experiments/010-dispatch-outcomes/004-new-work/README.md)

An independent review reproduced a missed email follow-up when archived reports crowded out the contact's worker. Search now accepts a matching worker name on its own and ranks words by how many workers share them. At 500 workers the final verification showed the intended owner 12/12 times and recorded that worker reading the mailbox 11/12 times. Original OpenPoke made the correct read 12/12 times and the reviewed version did so 2/12 times. The updated router used 58% fewer first-call input tokens than upstream in this comparison. [Email follow-up results](experiments/010-dispatch-outcomes/005-email-followups/README.md)

Claude Sonnet 4.6 passed 66/69 live trials on the fork through OpenRouter. The expected worker started on all 54 trials that needed one. One chat-recall question received no reply in three attempts. Original OpenPoke answered the same question 3/3 with Sonnet. [Sonnet validation and traces](experiments/011-sonnet-validation/README.md)

## Requirements
- Python 3.10+
- Node.js 18+
- npm 9+

## Quickstart
1. **Clone and enter the repo.**
   ```bash
   git clone --branch work/agent-overload https://github.com/Sahaj0312/openpoke-gmagic.git
   cd openpoke-gmagic
   ```
2. **Create a shared env file.** Copy the template and open it in your editor:
   ```bash
   cp .env.example .env
   ```
3. **Get your API keys and add them to `.env`:**
   
   **OpenRouter (Required)**
   - Create an account at [openrouter.ai](https://openrouter.ai/)
   - Generate an API key
   - Replace `your_openrouter_api_key_here` with your actual key in `.env`
   
   **Composio (Required for Gmail)**
   - Sign in at [composio.dev](https://composio.dev/)
   - Create an API key
   - Set up Gmail integration and get your auth config ID
   - Replace `your_composio_api_key_here` and `your_gmail_auth_config_id_here` in `.env`
4. **(Required) Create and activate a Python 3.10+ virtualenv:**
   ```bash
   # Ensure you're using Python 3.10+
   python3.10 -m venv .venv
   source .venv/bin/activate
   
   # Verify Python version (should show 3.10+)
   python --version
   ```
   On Windows (PowerShell):
   ```powershell
   # Use Python 3.10+ (adjust path as needed)
   python3.10 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   
   # Verify Python version
   python --version
   ```

5. **Install backend dependencies:**
   ```bash
   pip install -r server/requirements.txt
   ```
6. **Install frontend dependencies:**
   ```bash
   npm install --prefix web
   ```
7. **Start the FastAPI server:**
   ```bash
   python -m server.server --reload
   ```
8. **Start the Next.js app (new terminal):**
   ```bash
   npm run dev --prefix web
   ```
9. **Connect Gmail for email workflows.** With both services running, open [http://localhost:3000](http://localhost:3000), head to *Settings → Gmail*, and complete the Composio OAuth flow. This step is required for email drafting, replies, and the important-email monitor.

The web app proxies API calls to the Python server using the values in `.env`, so keeping both processes running is required for end-to-end flows.

## Project Layout
- `server/` – FastAPI application and agents
- `web/` – Next.js app
- `server/data/` – runtime data (ignored by git)

## License
MIT — see [LICENSE](LICENSE).
