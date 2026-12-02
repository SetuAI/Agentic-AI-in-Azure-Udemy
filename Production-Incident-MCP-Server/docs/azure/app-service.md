
# Azure App Service — the server on the internet

## What it does in this project

On your laptop, the MCP server runs at `http://127.0.0.1:8000/mcp`, and only your own AI app can reach it. **Azure App Service** runs the same code on the internet, at `https://<your-app-name>.azurewebsites.net/mcp`, so any AI app with the API key can connect.

- It runs **Python straight from a zip file**. No Docker, no container registry.
- It gives the server a **managed identity**: an Azure identity with **no password anywhere**. The server uses it to search Log Analytics, check text with Prompt Shields, and search the postmortems.
- It keeps the settings (the API key, the endpoints) as **App settings**, not in a file. So `.env` is never uploaded.

```
AI app ──HTTPS + "Authorization: Bearer <MCP_API_KEY>"──► App Service (startup.sh → uvicorn → mcp_server/server.py)
                                                              │  managed identity, read-only roles
                                                              ├──► Log Analytics      (Log Analytics Reader)
                                                              ├──► Content Safety     (Cognitive Services User)
                                                              └──► Azure AI Search    (Search Index Data Reader)
```

Do this guide **last**: the server needs everything else to exist first.

> Portal screens change from time to time. If a button has a slightly different name, look for the closest match.

---

## Step 1 — Create the web app

1. In the Azure portal, search for **App Services** → **Create** → **Web App**.
2. **Resource group:** the same one, `rg-incident-logs`.
3. **Name:** for example `app-incident-desk-<your-initials>`. It becomes the web address, so it must be unique.
4. **Publish:** **Code**. **Runtime stack:** **Python 3.12**. **Operating System:** **Linux**.
5. **Region:** the same region as your workspace, for example **Central India**.
6. **Pricing plan:** **Basic B1**. (Free F1 works for a quick try, but it sleeps after 20 minutes and has a daily CPU limit.)
7. **Review + create** → **Create**.

## Step 2 — Switch on the managed identity

1. Open the web app → **Settings → Identity** → **System assigned** tab.
2. **Status:** **On** → **Save** → **Yes**.

This creates an identity with the same name as the web app. It has **no** rights yet.

## Step 3 — Give the managed identity its 3 read-only roles

For each row, open the resource → **Access control (IAM)** → **Add** → **Add role assignment** → pick the role → **Next** → **Assign access to:** **Managed identity** → **Select members** → **App Service** → your web app → **Select** → **Review + assign**.

| Open this resource              | Role                          | Why                                    |
| ------------------------------- | ----------------------------- | -------------------------------------- |
| Log Analytics workspace         | **Log Analytics Reader**      | 8 of the 9 tools search the logs       |
| Content Safety resource         | **Cognitive Services User**   | Prompt Shields checks every log text   |
| Azure AI Search service         | **Search Index Data Reader**  | `search_postmortems`                   |

All 3 roles **only read**. Even if our code had a bug, Azure itself would refuse to change or delete anything. New roles can take up to 10 minutes to start working.

## Step 4 — Add the settings

Open the web app → **Settings → Environment variables** → **App settings** tab → **Add**, once per row → **Apply** → **Confirm**.

| Name                              | Value                                                                    |
| --------------------------------- | ------------------------------------------------------------------------ |
| `LOG_ANALYTICS_WORKSPACE_ID`      | the same value as in your `.env`                                         |
| `MCP_API_KEY`                     | the same value as in your `.env` (or a new one for Azure)                |
| `DISPLAY_TIMEZONE`                | `Asia/Kolkata`                                                           |
| `CONTENT_SAFETY_ENDPOINT`         | the same value as in your `.env`                                         |
| `AI_SEARCH_ENDPOINT`              | the same value as in your `.env`                                         |
| `POSTMORTEM_INDEX`                | `postmortems`                                                            |
| `CACHE_TTL_SECONDS`               | `300`                                                                    |
| `SCM_DO_BUILD_DURING_DEPLOYMENT`  | `true` (tells App Service to install `requirements.txt` from the zip)    |

**Do NOT add** `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` or `AZURE_CLIENT_SECRET`. Without them, `DefaultAzureCredential` uses the managed identity. With them, it would sign in as your laptop's app registration instead, which has more rights than the server needs.

## Step 5 — Set the startup command

1. **Settings → Configuration** → **General settings** tab.
2. **Startup Command:** `bash startup.sh`
3. **Save** → **Continue**.

`startup.sh` runs `python -m uvicorn mcp_server.server:app --host 0.0.0.0 --port $PORT`.

## Step 6 — Make the zip and upload it

The server needs only 2 folders and 2 files. From the project folder:

- Mac / Linux:

  ```
  zip -r app.zip config mcp_server requirements.txt startup.sh -x "*/__pycache__/*"
  ```

- Windows (PowerShell):

  ```
  Compress-Archive -Path config, mcp_server, requirements.txt, startup.sh -DestinationPath app.zip -Force
  ```

Then upload it (sign in first with `az login`):

```
az webapp deploy --resource-group rg-incident-logs --name <your-app-name> --src-path app.zip --type zip
```

The upload takes 1 to 3 minutes, because App Service installs the libraries. `app.zip` is in `.gitignore`, so it is never committed.

## Step 7 — Check it works

1. Open **Monitoring → Log stream** on the web app. You should see `Uvicorn running on http://0.0.0.0:8000`.
2. Without the key, the server must refuse you:

   ```
   curl -i https://<your-app-name>.azurewebsites.net/mcp
   ```

   Expected: `HTTP/1.1 401` and `{"error":"Missing or wrong API key"}`.
3. Open the MCP Inspector (`npx @modelcontextprotocol/inspector`), connect to `https://<your-app-name>.azurewebsites.net/mcp` with the header `Authorization` = `Bearer <your MCP_API_KEY>`, and run `get_error_summary` with `hours` = `48`.
4. Change the address in your client file (see [clients/README.md](../../clients/README.md)) to the Azure address.

## Updating the server later

Make the zip again (step 6) and run the same `az webapp deploy` command. App settings stay as they are.

---

## If something goes wrong

| What you see                                                   | Cause                                                              | Fix                                                                                     |
| -------------------------------------------------------------- | ------------------------------------------------------------------ | --------------------------------------------------------------------------------------- |
| Log stream: `MCP_API_KEY is empty`                             | the setting is missing                                             | Step 4                                                                                  |
| Log stream: `\r: command not found`                            | `startup.sh` was saved with Windows (CRLF) line endings            | Save it with **LF** endings, make the zip again, upload again                           |
| Log stream: `ModuleNotFoundError: No module named 'mcp'`       | the libraries were not installed                                   | Add `SCM_DO_BUILD_DURING_DEPLOYMENT=true` (step 4), then upload again                   |
| Log stream: `No module named 'config'`                         | the zip has an extra folder level inside it                        | Zip the folders themselves, not their parent folder (step 6)                           |
| Tools say `AuthorizationFailed` / `Forbidden`                  | a role is missing, or was added less than 10 minutes ago           | Step 3, then wait                                                                       |
| Every message shows `[hidden: ...]`                            | the managed identity lacks **Cognitive Services User**            | Step 3, Content Safety row                                                              |
| The tools sign in as the app registration                      | `AZURE_CLIENT_ID` etc. were added to App settings                  | Delete those 3 settings (step 4)                                                        |
| The first request after a while is slow                        | the app was idle and is starting again                             | On B1, **Configuration → General settings → Always on: On**                             |

## Cost

**Basic B1** costs roughly US$13 per month, charged by the hour. **Stop** the web app (Overview → **Stop**) when you are not recording, or delete the resource group when the course is done. A stopped app on a paid plan still costs the plan's price; only deleting the plan stops the charge.
