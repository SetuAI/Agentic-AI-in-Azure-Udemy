# Azure Monitor Workbook — the incidents as charts

## What it does in this project

The MCP server answers questions **in chat**. A **Workbook** shows the same facts **as charts**, in the Azure portal: errors over time, releases, error rates, where failures started, slow endpoints and the most common errors.

```
Log Analytics (AppLogs_CL, Deployments_CL)
        │
        ▼  6 KQL queries, saved in dashboards/incident-workbook.json
Azure Monitor Workbook (in the Azure portal, in your browser)
        │
        ▼
6 charts and tables, all following one time-range picker
```

A good way to use it in the course: ask the AI *"Why did payments fail last night?"*, then open the Workbook. The AI's answer and the charts should tell the same story.

## Why a Workbook

|                                 | Workbook                                                      |
| ------------------------------- | ------------------------------------------------------------- |
| Works on a Mac                  | Yes, it runs in the browser                                   |
| Cost                            | **Free**. It's part of Azure Monitor                    |
| New Azure service?              | **No**. It's saved next to your Log Analytics workspace |
| Same queries as the MCP server? | Yes, the same KQL, over the same two tables                   |

If someone later asks for Power BI, the same KQL queries carry over.

## Before you start

- The Log Analytics workspace exists, and the logs are uploaded ([log-analytics.md](log-analytics.md), step 6). In **Logs**, `AppLogs_CL | count` should show about 20,000 rows.
- Your own Azure account can read the workspace. As the person who created it, you can.

The Workbook signs in as **you**, the person viewing it. It doesn't use `incident-logs-loader`, and it needs nothing in `.env`.

> Portal screens change from time to time. If a button has a slightly different name, look for the closest match.

---

## Step 1 — Open Workbooks on your workspace

1. In the Azure portal, open your Log Analytics workspace (for example `law-incident-logs`).
2. On the left menu, under **Monitoring**, click **Workbooks**.
3. Click **+ New** (or **Empty** under *Quick start*). An empty Workbook opens in edit mode.

Opening it **from the workspace** matters: the Workbook then searches this workspace automatically.

## Step 2 — Paste the ready-made Workbook

1. On the toolbar at the top, click the **Advanced Editor** button. Its icon looks like `</>`.
2. At the top of the editor, choose **Gallery Template**.
3. Select all the text in the editor and delete it.
4. Open `dashboards/incident-workbook.json` from the project in VS Code, copy **all** of it, and paste it into the editor.
5. Click **Apply**.

The 6 charts appear. If the logs are older than 2 days, change the **Time range** at the top to **7 days**.

## Step 3 — Save it

1. Click **Done Editing**, then the **Save** icon (a floppy disk).
2. Fill in:
   | Field                    | What to enter                |
   | ------------------------ | ---------------------------- |
   | **Title**          | `Production Incident Logs` |
   | **Subscription**   | Your subscription            |
   | **Resource group** | `rg-incident-logs`         |
   | **Location**       | Leave as it is               |
3. Click **Apply** (or **Save**).

Next time, find it under your workspace → **Workbooks** → **Recently modified workbooks**. Anyone with access to the workspace can open it from there.

---

## What each chart shows

| Chart                                      | What to look for                                                                                                                                                                              | Which incident                        |
| ------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| **Errors per app, every 10 minutes** | A tall payments spike from about 02:10, and a notifications spike in the afternoon                                                                                                            | 1 (bad release) and 2 (SMS outage)    |
| **Error rate per app (%)**           | payments jumps far above 50%, then drops back to normal after 02:41                                                                                                                           | 1, and *"did the rollback fix it?"* |
| **Releases**                         | payments `v2.3.1` at 02:05 (*"Reduce DB connection pool size from 50 to 5"*), and the rollback at 02:41                                                                                   | 1                                     |
| **Where failed requests started**    | Most failed requests started in **payments**, not api-gateway                                                                                                                           | 1, and the root app                   |
| **Slowest endpoints (P95)**          | Which actions customers waited longest for                                                                                                                                                    | —                                    |
| **Top 10 error messages**            | *"Timed out waiting for a database connection"* (payments) and *"SMS provider QuickSMS returned 503"* (notifications) near the top, with api-gateway's own 504 and 503 lines next to them | 1 and 2                               |

Times follow **your browser's time zone**. On a laptop set to India time, they match the times in the MCP server's answers.

**One thing to point out to students:** the Workbook shows log text exactly as it's stored. Incident 4, the poisoned log line, appears here as plain text. Prompt Shields only protects what our server sends to the AI. That's harmless in a chart, because no AI reads it.

---

## The 6 queries

These are the queries inside `dashboards/incident-workbook.json`. You can also paste any of them into the workspace's **Logs** page to try them on their own. The Workbook applies the **Time range** picker to each one automatically.

**1. Errors per app, every 10 minutes** (line chart)

```kusto
AppLogs_CL
| where Level == "ERROR"
| summarize Errors = count() by Service, bin(TimeGenerated, 10m)
| order by TimeGenerated asc
```

- `bin(TimeGenerated, 10m)` puts every line into a 10-minute window, like the spike rule in the MCP server.

**2. Error rate per app (%)** (line chart)

```kusto
AppLogs_CL
| summarize ErrorRatePct = round(100.0 * countif(Level == "ERROR") / count(), 1) by Service, bin(TimeGenerated, 10m)
| order by TimeGenerated asc
```

- `countif(Level == "ERROR") / count()` is the share of lines that were errors. Times 100, it's a percentage.

**3. Releases** (table)

```kusto
Deployments_CL
| project Time = TimeGenerated, Service, Version, DeployedBy, ChangeNote
| order by Time asc
```

**4. Where failed requests started** (bar chart)

```kusto
AppLogs_CL
| where Level == "ERROR"
| summarize arg_min(TimeGenerated, Service) by RequestId
| summarize FailedRequests = count() by RootService = Service
| order by FailedRequests desc
```

- `arg_min(TimeGenerated, Service) by RequestId` keeps, for each failed request, only its **earliest** error line. That line's app is where the failure started. It's the same logic as the `find_root_service` tool.

**5. Slowest endpoints** (table)

```kusto
AppLogs_CL
| where Service == "api-gateway"
| summarize Requests = count(), AvgMs = round(avg(DurationMs)), P95Ms = round(percentile(DurationMs, 95)), Errors5xx = countif(StatusCode >= 500) by Endpoint
| top 10 by P95Ms
```

- Only api-gateway lines, because api-gateway writes one line per request with its **total** time. It's the same logic as the `get_slow_endpoints` tool.

**6. Top 10 error messages** (table)

```kusto
AppLogs_CL
| where Level == "ERROR"
| summarize Count = count(), FirstSeen = min(TimeGenerated), LastSeen = max(TimeGenerated) by Service, Message
| top 10 by Count
```

---

## If something goes wrong

| What you see                                                          | Cause                                                     | Fix                                                                                                           |
| --------------------------------------------------------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Every chart says *"The query returned no results"*                  | The logs are older than the time range                    | Change **Time range** to **7 days**. If still empty, run `AppLogs_CL \| count` in **Logs** |
| *"Failed to resolve table or column expression named 'AppLogs_CL'"* | The Workbook isn't looking at your workspace              | Open it from the workspace → **Workbooks** (Step 1), not from Azure Monitor's own page                 |
| **Advanced Editor** says the JSON isn't valid                   | Part of the file was missed while copying                 | Copy the whole file again, from the first `{` to the last `}`                                             |
| You can't save                                                        | Your account can't create resources in the resource group | Ask for the **Workbook Contributor** role on `rg-incident-logs`                                       |

## Cost

Workbooks are free. Each chart runs a normal Log Analytics query, which is free on the standard plan.
