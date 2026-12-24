# The MCP server

`partcheck mcp` lets an AI agent inspect parts and run checks. The
[README](../README.md#ai-agents-mcp) says how to set it up.

## Tools

| Tool | Arguments | Returns |
|---|---|---|
| `inspect_part` | `part`, `first_face`, `max_faces` | size, volume, area and up to 100 faces at a time |
| `preview_selection` | `part`, `selector`, `image` | the faces that match, and a PNG with them in orange |
| `run_check` | `check_file`, `time_limit_s` | verdict, checks, setup, assumptions, warnings, `run_id` |
| `get_report` | `run_id` | the same, with each mesh, the balance of forces, material and solver versions |
| `list_materials` | | properties and source of each built-in material |

A [check file](check-files.md) says how to test a part, and `run_check` takes only files. That
way there is always something for a person to read, review and run again. `selector` is written
as in a check file.

Every result states its units. No result holds a mesh or a stress field. Reports are kept in
memory, the last 50, until the server stops.

## What the agent is told

- **pass**: every requirement is met by more than the uncertainty, under the assumptions listed.
- **fail**: a requirement is not met.
- **inconclusive**: `meaning` starts with "INCONCLUSIVE. This is NOT a pass" and gives the
  reason. `safety_factor` is null, because the stress has no trustworthy value.
- **a tool error** that starts with "NO VERDICT": the check was not carried out.

An agent can still misreport a result. The verdict in the transcript is the one that counts.

## Limits

| Option | Default | Limits |
|---|---|---|
| `--allow-dir DIR` | the current folder | what may be read; repeat it for more folders |
| `--max-file-mb MB` | 20 | the size of a STEP file |
| `--max-nodes N` | 100000 | the size of a mesh, whatever the check file asks for |
| `--max-runs N` | 2 | checks at the same time; one more is refused, not queued |
| `--time-limit S` | 900 | seconds for each check |

A check that reaches the time limit gives no verdict. `inspect_part` and `preview_selection` have
a limit of two minutes, and at most two of them run at once.

A run with 100 000 nodes can need over 2 GB of memory. A part with a great many small features may
give a first mesh over the node limit. That is only known once Gmsh has made it, so until then
only the time limit applies.

## Long runs

A check takes from seconds to minutes. The server reports progress at each step, and at least
every five seconds. If the client cancels, stops waiting or disconnects, the solver is stopped
and its files are deleted. This also happens if the server itself is killed.

Some clients give up on a tool after a time of their own, often a minute, even if there is
progress. Then raise the client's limit, or put `settings: {max_nodes: 20000}` in the check file.
In Claude Code the limit is `MCP_TOOL_TIMEOUT`, in milliseconds, and is long by default.

## Security

Suppose that the agent has been misled, or that a STEP or check file is hostile.

- **Files.** Only `.step`, `.stp`, `.yaml` and `.yml` files inside the allowed folders are read. Links are
  followed first, so a link cannot lead outside. A path outside gives the same error
  whether or not the file exists. The server reads each file once and works on that copy.
- **References.** A STEP file can say that its geometry is in another file, anywhere on the disk.
  The server refuses such files.
- **Code.** No tool takes code or a command, and check files are plain data. Python modules
  in the allowed folders are never imported.
- **Isolation.** Each job runs in a process of its own, in a temporary folder. If a file crashes the
  CAD kernel, the server goes on.

What this does not cover:

- The job runs as you, not in a sandbox. A flaw in the CAD kernel, Gmsh or CalculiX that lets a file
  run code would not be contained. Run the server in a container if you do not trust your parts.
- Hard links look like ordinary files and cannot be told apart.
- On Windows, if a job's process is killed from outside, its solver runs on until it finishes.
