# Azure Managed Grafana — a live incident dashboard

## What it does in this project

**Grafana** is a popular dashboard tool used by on-call teams. **Azure Managed Grafana** is Grafana run by Azure for you: no server to install, and you sign in with your Microsoft account.

In this project it shows the same 6 views as the Workbook ([workbook.md](workbook.md)), as a dashboard on-call engineers can keep open on a screen:

```
Log Analytics (AppLogs_CL, Deployments_CL)
        │
        ▼  Grafana's managed identity reads it (Monitoring Reader role, read only)
Azure Managed Grafana
        │
        ▼  dashboards/grafana-dashboard.json, imported once
"Production Incident Logs" dashboard
```

## Workbook or Grafana: why both?

|                    | Azure Monitor Workbook     | Azure Managed Grafana                                                            |
| ------------------ | -------------------------- | -------------------------------------------------------------------------------- |
| Where it opens     | Inside the Azure portal    | Its own web address, like `https://grafana-incident-ab-xxxx.grafana.azure.com` |
| Cost               | **Free**             | **Paid**: billed every hour the Grafana workspace exists                   |
| New Azure service? | No                         | **Yes**                                                                    |
| Best for           | Investigating inside Azure | A screen the on-call team keeps open; teams that already use Grafana; alerts     |
| Same queries?      | Yes                        | Yes, plus Grafana's `$__timeFilter` for the time picker                        |

For the course: the Workbook is the free, everyday option. Grafana shows students the tool many companies actually use. **Delete the Grafana workspace after recording**, so it stops costing money.

## How Grafana signs in to Log Analytics

Grafana gets its own **managed identity** (an identity with no password, like our web app's). When you create Grafana, the portal gives that identity the **Monitoring Reader** role on your subscription:

- It can **read** monitoring data, including Log Analytics queries.
- It can **never** change or delete anything.

People who **open** Grafana sign in with their own Microsoft account. The person who creates it gets the **Grafana Admin** role inside Grafana.

> Portal screens change from time to time. If a button has a slightly different name, look for the closest match.

---

## Step 1 — Create the Grafana workspace

1. In the Azure portal search bar, type **Azure Managed Grafana**, and click it.
2. Click **+ Create**.
3. **Basics** tab:

   | Field                     | What to enter                                                  | Why                                                       |
   | ------------------------- | -------------------------------------------------------------- | --------------------------------------------------------- |
   | **Subscription**    | Your subscription                                              |                                                           |
   | **Resource group**  | `rg-incident-logs`                                           | Keeps the project together                                |
   | **Location**        | The same region as your workspace (or the nearest one offered) | Faster queries                                            |
   | **Name**            | For example `grafana-incident-<your initials>`               | It becomes part of the web address, so it must be unique  |
   | **Pricing plan**    | **Standard**                                             | The only plan for new workspaces                          |
   | **Instance size**   | **X1**                                                   | The smaller, cheaper size. You can't go back down from X2 |
   | **Grafana version** | The latest offered                                             |                                                           |
   | **Zone redundancy** | **Disabled**                                             | Adds cost, and isn't needed for a course                  |
4. Click **Next : Advanced**. Leave both options off.
5. Click **Next : Permission**:

   | Option                                                                                              | Setting          |
   | --------------------------------------------------------------------------------------------------- | ---------------- |
   | **System assigned managed identity**                                                          | **On**     |
   | **Add role assignment to this identity with 'Monitoring Reader' role on target subscription** | **Ticked** |
   | **Grafana administrator role → Include myself**                                              | **Ticked** |

   If you don't see the role options, your account isn't an **Owner** of the subscription. Ask an Owner to create it, or to give you the **Grafana Admin** role afterwards.
6. Click **Next : Networking**. Keep **public access** on.
7. Click **Review + create**, then **Create**. It takes a few minutes.

## Step 2 — Open Grafana

1. When it finishes, click **Go to resource**.
2. On the **Overview** page, click the **Endpoint** link.
3. Sign in with your Microsoft account if it asks. The Grafana home page opens.

## Step 3 — Copy your workspace's resource ID

The dashboard needs to know **which** Log Analytics workspace to read.

1. Back in the Azure portal, open your Log Analytics workspace.
2. On the left menu, click **Settings → Properties** (or **Overview → JSON View**).
3. Copy the **Resource ID**. It looks like:

   ```
   /subscriptions/1a2b3c4d-.../resourceGroups/rg-incident-logs/providers/Microsoft.OperationalInsights/workspaces/law-incident-logs
   ```

## Step 4 — Import the dashboard

1. In Grafana, on the left menu, click **Dashboards**.
2. Click **New** → **Import**.
3. Click **Upload dashboard JSON file** and choose `dashboards/grafana-dashboard.json` from the project. (Or open the file in VS Code, copy all of it, and paste it into the text box.)
4. Click **Load**, then **Import**.

The dashboard opens. The charts show errors until you complete Step 5.

## Step 5 — Point it at your workspace

1. At the top of the dashboard there are two boxes:
   - **Data source**: choose **Azure Monitor**. (Azure Managed Grafana creates it for you, already signed in with its managed identity.)
   - **Workspace resource ID**: delete the example text, and paste the resource ID from Step 3. Press **Enter**.
2. The charts fill in. If the logs are older than 2 days, change the time picker at the top right to **Last 7 days**.
3. Click the **Save dashboard** icon at the top. Tick **Save current variable values as dashboard default**, then **Save**. Now the dashboard remembers your workspace.

---

## What each panel shows

| Panel                                      | What to look for                                                                   | Which incident                        |
| ------------------------------------------ | ---------------------------------------------------------------------------------- | ------------------------------------- |
| **Errors per app, every 10 minutes** | A tall payments spike from about 02:10, and a notifications spike in the afternoon | 1 and 2                               |
| **Error rate per app (%)**           | payments jumps far above 50%, then drops back after 02:41                          | 1, and *"did the rollback fix it?"* |
| **Releases**                         | payments `v2.3.1` at 02:05, and the rollback at 02:41                            | 1                                     |
| **Where failed requests started**    | **payments**, not api-gateway                                                | 1                                     |
| **Slowest endpoints (P95)**          | Which actions customers waited longest for                                         | —                                    |
| **Top 10 error messages**            | The database connection timeouts and the QuickSMS 503s near the top                | 1 and 2                               |

These are the same 6 queries as the Workbook, listed with explanations in [workbook.md](workbook.md). The only difference: each Grafana query has one extra line, `| where $__timeFilter(TimeGenerated)`, which connects it to Grafana's time picker.

Times follow your browser's time zone. As with the Workbook, the poisoned log line (incident 4) appears here as plain text: Prompt Shields only protects what our server sends to the AI.

---

## If something goes wrong

| What you see                                                    | Cause                                                              | Fix                                                                                                                                                                                                                  |
| --------------------------------------------------------------- | ------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Every panel shows an error mentioning the resource              | The **Workspace resource ID** box still has the example text | Step 5                                                                                                                                                                                                               |
| *"Authorization failed"* or *"does not have authorization"* | Grafana's managed identity has no role                             | Grafana workspace → **Settings → Identity** → **Azure role assignments** → add **Monitoring Reader** on the subscription (or **Log Analytics Reader** on the workspace). Wait 10 minutes |
| *"No data"*                                                   | The logs are older than the time picker                            | Choose **Last 7 days**                                                                                                                                                                                         |
| No **Azure Monitor** in the Data source box               | The data source wasn't created                                     | **Connections → Data sources → Add data source → Azure Monitor** → authentication **Managed Identity** → **Save & test**                                                                      |
| You can't open Grafana: *"no permission"*                     | You don't have a Grafana role                                      | An Owner adds you: Grafana workspace → **Access control (IAM)** → **Grafana Admin**                                                                                                                    |

## Cost

The **Standard X1** plan is billed every hour the Grafana workspace exists, whether anyone looks at it or not. After recording, delete it: Grafana workspace → **Overview** → **Delete**. The dashboard JSON stays in the project, so you can import it again in two minutes.

For current prices, see the [Azure Managed Grafana pricing page](https://azure.microsoft.com/pricing/details/managed-grafana/).
