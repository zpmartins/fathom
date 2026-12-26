# Connect your tools

Fathom works with any mail, calendar, chat, issue or wiki tool that has an **MCP server**. It does not know any of them by name, so you tell it once which server does which job. This page shows how, in pictures first.

```mermaid
flowchart LR
  a["1 Add the server<br/>Settings → MCP servers"] --> b["2 Press Test<br/>its tools are listed"]
  b --> c["3 Set each tool<br/>Run, Ask me or Block"]
  c --> d["4 Pick it for a job<br/>Settings → Integrations → Connections"]
  c --> e["5 Turn on an agent for it<br/>Agents for your tools"]
```

![Settings → Integrations → Connections: one row for each job](images/connections/1-connections-light.png)

## Two ways Fathom uses a server

| | Who calls the tool | What you set |
|---|---|---|
| **An agent** answers you, for example "what is the status of ABC-123?" | a model, under your approvals | Run, Ask me or Block for each tool ([picture guide](mcp-tool-settings.md)) |
| **A connection** does one fixed job, for example ticking a to-do when its issue is closed | Fathom's own code, no model | the server, the tool, its arguments and where the answer is |

You need connections only for the jobs you want. Everything else works without them.

## The jobs

| Job | What you get | Where to go on |
|---|---|---|
| **Capture from email** | mail yourself `[fathom] …` and it is captured | [From your phone, by email](daily-use.md#from-your-phone-by-email) |
| **Calendar** | `[fathom event] …` mails go into your calendar when you press **Add to calendar** | [F-038](../features/F-038-calendar-capture.md) |
| **Issue tracker** | a to-do that names an issue follows it | [F-048](../features/F-048-issue-todos.md) |
| **Status pages** | publish a status report to your team's wiki | [F-049](../features/F-049-status-publish.md) |
| **Received files** | files from mails and chats are kept with your pages | [F-020](../features/F-020-received-files.md) |
| **Drafted replies** | the replies you reviewed are sent through the right server | [F-007](../features/F-007-email-calendar.md) |

## Fill in a connection

![The issue tracker connection, open](images/connections/2-issues-form-dark.png)

Three questions for each tool:

1. **Which tool?** Start typing: the tools the server offered at its last **Test** are listed.
2. **What does it need?** The arguments, as JSON. Fathom replaces the words in braces, such as `{key}`, before it calls; the hint under the box lists them. Anything else you write is sent as it is, so a project or site id goes here too.
3. **Where is the answer?** A dotted path into the tool's reply.

To find the last two, look at the server's documentation, or ask Fathom in chat to call the read tool once and show you the raw reply. Then follow the names down:

```json
{ "issue": { "title": "Export fails", "state": { "name": "In review", "group": "doing" } } }
```

Here the status name is `issue.state.name` and the status group is `issue.state.group`. When a reply is itself a list, its path is `.` (a dot).

### Example: an issue tracker

```yaml
issue_todos:
  enabled: true
  source:
    server: tracker                        # its name under MCP servers
    get:
      tool: get_issue
      args: {id: "{key}"}
      status: issue.state.name
      category: issue.state.group          # only if statuses are grouped
    transition:                            # sets the status; add transitions: if the tracker lists named moves
      tool: update_issue
      args: {id: "{key}", state: closed}
    done: [done, closed]
```

### Example: a team wiki

```yaml
publish:
  source:
    server: wiki
    space: TEAM                            # the default place; a page's publish_space wins
    create:
      tool: create_page
      args: {space: "{space}", title: "{title}", markdown: "{body}"}
      id: page.id
    update:
      tool: update_page
      args: {id: "{page}", title: "{title}", markdown: "{body}"}
```

Settings writes the same thing into `config.yaml`; every key is in the [configuration reference](../architecture/configuration.md#connections). `fathom connections` lists what does each job now.

## Turn on an agent for your tools

![Agents for your tools: pick the server](images/connections/3-agents-light-nautical.png)

Under **Agents for your tools**, **Issues and team wiki** brings the `work-tracker` agent and **Chat** the `chat` agent. Pick your servers and press **Turn on**. In a terminal:

```bash
fathom plugins enable work-tracker --set issues=tracker --set wiki=wiki
fathom plugins enable chat --set server=chat
```

Mail and calendar need no plugin: the built-in `inbox-calendar` agent uses the servers named `mail` and `calendar`.

## Coming from 0.1.0

Nothing to do. The first `fathom` command turns the old integrations into connections and tells you what it changed; your servers, sign-ins, approvals and agents stay. The one habit to change: link a to-do with `issue ABC-123` or `ticket ABC-123`. [What moved where](../features/F-019-integration-plugins.md#upgrading-from-010).
