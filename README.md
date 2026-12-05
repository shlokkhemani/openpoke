# OpenPoke 🌴

OpenPoke is a simplified, open-source take on [Interaction Company’s](https://interaction.co/about) [Poke](https://poke.com/) assistant—built to show how a multi-agent orchestration stack can feel genuinely useful. It keeps the handful of things Poke is great at (email triage, reminders, and persistent agents) while staying easy to spin up locally.

- Multi-agent FastAPI backend that mirrors Poke's interaction/execution split, powered by [OpenRouter](https://openrouter.ai/).
- Gmail tooling via [Composio](https://composio.dev/) for drafting/replying/forwarding without leaving chat.
- Trigger scheduler and background watchers for reminders and "important email" alerts.
- Next.js web UI that proxies everything through the shared `.env`, so plugging in API keys is the only setup.

## Agent overload in this fork

Original OpenPoke included every saved worker in the interaction agent’s prompt. This fork shows **up to five candidates** on user turns and worker callbacks.

With 500 saved workers, this fork used **63% fewer input tokens on the first router call** for a weekly reminder and saved the correct schedule in **6/6 trials**, matching upstream. To check whether the router followed the evidence, I kept the request and worker histories fixed, then swapped which worker owned the reminder. The correct worker ran and paused only that reminder in **12/12 trials with ownership lookup enabled**, versus **0/12 with it disabled**.

![OpenPoke shortlists up to five workers, then the interaction agent can reply directly or dispatch a worker and report its result.](docs/diagrams/flow-diagram.png)

- **Find the worker.** For “Did Alice reply yet?”, the router searches names and past reports. A distinctive name like “Alice” carries more weight than “reply.” For “Did that supplier reply?”, the previous chat turn can break a tie. Reminders and reviewed drafts also have a recorded owner the router can look up directly. [History search](experiments/010-dispatch-outcomes/005-email-followups/README.md) · [Owner lookup](server/services/work_lookup.py)
- **Start the work.** The router can assign an existing worker or name a new one for an independent task. The first worker to enter execution triggers the progress message the user sees. A reply or clarification can finish without starting a worker. [Dispatch implementation and tests](experiments/010-dispatch-outcomes/README.md)

### Results at 500 saved workers

These GPT-5.4 trials compared the fork with unmodified OpenPoke. Token counts cover the first router call.

| Task | Measure | Original OpenPoke | This fork |
| --- | --- | ---: | ---: |
| Weekly reminder | Input tokens | 9,292 | **3,480** (63% fewer) |
| Weekly reminder | Correct schedule saved | 6/6 | **6/6** |
| Email follow-up | Mean input tokens | 7,586 | **3,198** (58% fewer) |
| Email follow-up | Thread’s owner started and read the mailbox | 12/12 | **11/12** |

The email owner appeared on all 12 shortlists. In the missed trial, the router told the user there was no reply without checking the inbox. [Reminder trials](experiments/010-dispatch-outcomes/004-new-work/README.md) · [Email trials](experiments/010-dispatch-outcomes/005-email-followups/README.md)

<details>
<summary><strong>How the experiments shaped the fix</strong></summary>

1. **The first shortlist saved tokens and missed assignments.** At 500 workers it used 65.5% fewer router input tokens across the benchmark, but passed 49/60 strict routing trials against 56/60 with the full roster. In some misses the intended worker was already visible and the router only acknowledged the request. That prompted a separate check for actual worker starts. [Early routing comparison](experiments/006-worker-shortlist/001-repeats/README.md)
2. **Old reports could hide the active owner.** An early execution suite passed 60/66 trials at both 10 and 500 workers. A separate photo-reminder test fell from 6/6 to 0/6 when archived exhibits filled the shortlist. The fork now promotes the owner in the reminder record. In a second test, swapping which worker owned the reminder while keeping the request and histories fixed gave 0/12 correct changes with ownership lookup off and 12/12 with it on. [Roster-size test](experiments/010-dispatch-outcomes/001-roster-scale/README.md) · [Ownership experiment](experiments/010-dispatch-outcomes/003-ownership/README.md)
3. **Some requests need a new worker.** An earlier fork replied to the weekly spectrometer request six times and created zero reminders. The revised router can keep going after a progress update and assign a newly named worker. It saved the schedule 6/6 times. [New-work experiment](experiments/010-dispatch-outcomes/004-new-work/README.md)
4. **Email follow-ups need a fresh read.** An independent review found that generic “No reply yet” reports crowded Alice’s worker out. After the ranking and prompt changes, correct mailbox reads rose from 2/12 on the reviewed fork to 11/12 in verification. [Email regression and traces](experiments/010-dispatch-outcomes/005-email-followups/README.md)

</details>

### How to verify the results

The evaluator sends each request through the chat handler and records worker entry, SQLite reminder changes, simulated Gmail operations, and user-visible replies. For two drafts with the same subject, the fork binds approval to the displayed draft ID. The test checks that the worker sends that exact draft once and confirms after the provider receipt. [Draft handling](server/services/gmail/drafts.py) · [Test cases](experiments/010-dispatch-outcomes/cases.json) · [Evaluator and reproduction commands](experiments/010-dispatch-outcomes/README.md#reproduce)

With the server dependencies installed, run the dispatch tests offline from the repo root.

```sh
python3 experiments/010-dispatch-outcomes/test_execution.py
```

**Second-model check.** Sonnet 4.6 started the expected worker on **54/54** trials that needed one and passed **66/69** overall. All three misses came from a direct question about a reference already in chat. The fork stayed silent each time. Original OpenPoke answered it **3/3** with the same model. [Sonnet results and traces](experiments/011-sonnet-validation/README.md)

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
