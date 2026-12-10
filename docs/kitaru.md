# Recording and replaying StudyBot with Kitaru

StudyBot records each chat turn as one Kitaru session, and Kitaru can replay those turns. Recording is off until you set `KITARU_AGENT_ID`. The code lives in `backend/app/recording/` and `backend/app/kitaru_entry.py`.

## What one session holds

```
invoke_agent studybot                    span      inputs: {"turns": [..., {"inputs": question}]}
└─ invoke_agent tutor                    span      inputs: question; outputs: answer
   ├─ chat gpt-4o-mini                   llm_call
   ├─ execute_tool search_lessons        tool_call full lesson text
   │  └─ retrieve lessons                span      pgvector search: document ids + scores
   │     └─ embeddings text-embedding-3-small  llm_call  tokens, vector size (not the vector)
   └─ chat gpt-4o-mini                   llm_call
```

Names follow the OpenTelemetry GenAI conventions (`invoke_agent`, `chat`, `execute_tool`, `embeddings`), and every node carries matching `gen_ai.*` attributes. Retrieval is shaped like OpenInference (Arize Phoenix): a RETRIEVER span with its EMBEDDING call inside. Replay details use `replay.*` attributes (`replay.policy`, `replay.mocked`, `replay.override`). A tool answered from history has no retrieval children, because nothing was fetched.

Developer details in the app shows each answer's Kitaru status: `disabled`, `recorded`, `partial` (incomplete, marked failed in Kitaru), or `unrecorded` (Kitaru was unreachable; the chat still answered).

## Turn on recording

```bash
kitaru login https://YOUR-KITARU-SERVER
cd backend
kitaru agent register studybot \
  --command "uv run python -m app.kitaru_entry" \
  --working-dir "$PWD" \
  --timeout-seconds 300 \
  --description "StudyBot JavaScript tutor: one tutor agent with tools"
kitaru agent list          # copy the studybot id
```

Put the id in `backend/.env` as `KITARU_AGENT_ID`, then restart the backend. A `kitaru login` expires, so for long-running use create an API key and set `KITARU_API_URL` and `KITARU_API_KEY` instead.

## Run a worker

Replays run on a worker that has this code, your OpenAI key, and the database URL. Your laptop works:

```bash
cd backend
kitaru worker start --claim agent --concurrency 10
```

The worker runs `app/kitaru_entry.py` once per replayed session. It reads the recorded question and history, answers again, records a `replay` session, and never writes to the chat database. Exit code 0 means success, 1 means the turn or the recording failed, and 2 means the replay was rejected before anything ran.

Try the entry script without Kitaru: `uv run python -m app.kitaru_entry "Explain closures"`.

## What a replay can change

| Override | Effect |
|---|---|
| `model` | A string swaps every model call. Use a map such as `{"gpt-4o-mini": "gpt-4.1-mini"}` to target one model. OpenAI models only. |
| `model_params` | `temperature`, `top_p`, `max_tokens`, `seed` |
| `prompt` | Replaces the question for the whole turn |
| `system_prompt` | Replaces the tutor's whole prompt, including scope and task rules. |

| Tool policy | Effect |
|---|---|
| `passthrough` | Runs the real tool (the default). All three tools only read data. |
| `history` | Returns the recorded result for the same tool and arguments |
| `static` | Returns a result you define, matched `exact` or `subset` |
| `llm` | Rejected |

A miss follows `on_miss`: `fail`, `error_result`, or `passthrough`. Anything unsupported is rejected before the first model call.

## Running an experiment

An experiment replays a group of recorded turns (a cohort) with one change, scores the originals and the replays with the same evaluators, and shows what improved and what regressed. The experiment holds the change (override, tool policy, evaluators). Each experiment run picks one cohort version and one agent version, so the same experiment can be re-run on a new candidate.

### Override or new version?

Use an override for the model, `model_params`, the question, or the tutor's prompt. Anything else needs a new agent version: tools, lessons, any code.

### Make a candidate version

A version stores how to run the code (command and folder), not the code itself. Kitaru's docs put it this way: "reproducibility also requires the worker to use the intended checkout, commit, or container image." So each candidate gets its own git worktree, and only committed code ends up in it.

1. Commit everything on your main checkout first. That commit is the baseline.
2. Create a worktree and branch for the candidate, make one change, and commit it:

```bash
cd ~/projects/capstone-prototypes/lsbot-app
git worktree add ../studybot-exp/fix-sure -b exp/fix-sure
cd ../studybot-exp/fix-sure/backend
# edit one thing, for example app/agents/prompts.py
git commit -am "Classifier: 'sure' after a JavaScript offer is in scope"
uv sync
cp ~/projects/capstone-prototypes/lsbot-app/backend/.env .
```

3. Register the folder as a new version, labelled with the branch and commit:

```bash
kitaru agent version register studybot \
  --command "uv run python -m app.kitaru_entry" \
  --working-dir "$PWD" \
  --timeout-seconds 300 \
  --display-version "fix-sure-$(git rev-parse --short HEAD)" \
  --description "Classifier: treat 'sure' after a JavaScript offer as in scope" \
  --tool search_lessons --tool get_code_example --tool get_mock_progress
```

Treat a registered version as frozen. To change it, commit again and register another version. Don't edit or delete a worktree while experiments still use its version.

### Run it

This part is for an experiment that is not a Loop. A Loop refuses the policy below: see [Run a Loop on AWS](#run-a-loop-on-aws).

Use the same evaluators for both sides (`--evaluate-baselines`) and change one thing per experiment. For lesson search, a `history` policy with `on_miss: fail` keeps lesson results out of the comparison:

```json
{"default": {"type": "passthrough"}, "tools": {"search_lessons": {"type": "history", "scope": "cohort_version", "on_miss": "fail"}}}
```

One worker serves every version, because each task runs in its own version's folder. Read the result as improved, regressed, trade-off, or inconclusive.

### Adopt the change

Merge the branch into main, register a new version for the main folder, put its id in `backend/.env` as `KITARU_AGENT_VERSION_ID`, and restart the backend. The live app's sessions are then labelled with the code that actually produced them. Remove old worktrees with `git worktree remove` once no experiment needs them.

## Run a Loop on AWS

A Loop of Evalve runs its Replays on AWS, in a container of an agent image. The laptop worker and the worktrees above are not used for a Loop. `evalve build` (from the `evalve-deploy` repo) builds the agent image from one commit with the `Dockerfile` at the root of this repo, checks it, pushes it, and registers one new agent version for it.

### Build and register an agent version

Commit your change first, because `evalve build` builds the current commit. Then run this from the root of the repo:

```bash
export KITARU_API_URL=https://YOUR-KITARU-SERVER
export KITARU_API_KEY=<your Kitaru API key>
evalve build --agent studybot --command "/app/.venv/bin/python -m app.kitaru_entry" --timeout-seconds 300 --tool search_lessons --tool get_code_example --tool get_mock_progress --secret OPENAI_API_KEY --secret DATABASE_URL --env OPENAI_MODEL=gpt-4o-mini
```

- The image holds only `backend/`, in `/app`. The environment is `/app/.venv`, on Python 3.13.
- The command has no `uv`, so nothing can sync when a Replay starts.
- `evalve build` builds the commit, so `backend/.env` is not in the image. The `.dockerignore` at the root keeps it out of a plain `docker build .` on a laptop too. The model key and `DATABASE_URL` are Kitaru secrets on the agent version. If Kitaru does not have a secret of that name, `evalve build` makes it, from the environment variable of the same name or from a hidden prompt.
- The `kitaru` version in `backend/pyproject.toml` and the tag of the base image in the `Dockerfile` must be the version of the Kitaru server. The `Dockerfile` also pins the base image by digest, so that a replaced tag cannot change the image. For a new Kitaru version, change the version, the tag and the digest together, then run `uv lock`. The digest is the first `Digest:` line of `docker buildx imagetools inspect zenmldocker/kitaru-worker:<version>`.

To build and check the image with no push and no new agent version, add `--no-push`. That needs only `KITARU_API_URL`.

### The tool policy of a Loop

```json
{"default": {"type": "history", "scope": "baseline", "on_miss": "error_result"}}
```

A Loop refuses the type `passthrough`, the scopes `cohort_version` and `agent`, and the type `llm`. With `baseline`, a tool call with new inputs is a miss, and the agent then sees an error result for that call. The evaluators still score that session.

### Register the two judges

The two judges call OpenAI. On AWS, the key comes from a Kitaru provider connection of type `openai`. Kitaru puts the key in the environment of a judge only when the judge has a connection schema, so register each judge with the provider and the schema:

```bash
cd backend
kitaru evaluator register studybot-professional-response \
  --script evaluators/professional_response.py --entrypoint evaluate \
  --provider openai --connection-schema evaluators/openai_connection.schema.json
kitaru evaluator register studybot-pedac-grounding \
  --script evaluators/pedac_grounding_judge_v3.py --entrypoint judge \
  --provider openai --connection-schema evaluators/openai_connection.schema.json
```

`kitaru evaluator version register` has no flags for the provider and the schema. With the CLI, a judge that was registered without them needs a new evaluator, with a new name.

## Not verified yet

Everything above is tested with fake models and a fake Kitaru server. Two things still need a real server: that sessions appear as expected, and that `history` lookups find the recorded tool calls (that depends on the server computing the same cache key from the recorded tool inputs).

### Meter Scope Handling

Register `backend/evaluators/scope_handling.py` as a new version of the Scope Handling
evaluator, using the OpenAI provider and `backend/evaluators/openai_connection.schema.json`
for the connection. Select that version for new Loops. On Evalve-managed workers,
`EVALVE_BACKEND_URL` points to the backend at the `/evalve` prefix. Standalone workers
can set the same variable to enable reporting. Use HTTPS outside localhost.

When OpenAI returns token counts, the evaluator reports its call before returning the
Kitaru verdict or raising an error for a missing verdict. The report includes the exact
model ID, the provider token counts and the request start time in UTC. It uses the task
token supplied by Kitaru. If delivery fails, the evaluator still returns its verdict
when it has one, and Evalve can estimate the Judge cost.
