# Microsoft Entra ID — who is allowed in

## What is Entra ID?

**Microsoft Entra ID is Azure's sign-in system.** (Its old name was Azure Active Directory.)

Every Azure service asks two questions before it does anything:

1. **Who are you?** This step is called **authentication**.
2. **Are you allowed to do this?** This step is called **authorization**.

Entra ID answers both. Log Analytics, Content Safety and AI Search all check with Entra ID before they do any work.

---

## Why does our project need it?

When **you** use the Azure portal, you sign in with your email and password.

But our Python scripts can't type an email and password into a browser. They run on their own. So they need **their own identity**, and Entra ID is where we create it.

When `send_logs.py` runs, it says to Azure: *"I am `incident-logs-loader`, and here is my password."* Azure checks that with Entra ID, and only then accepts the logs.

### Why not just use a key for each service?

Most Azure services also offer **keys**: long passwords, one per service. We could have used those. We chose Entra ID instead, for four reasons:

| With service keys                                         | With Entra ID                                                                                                                     |
| --------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| A key for every service: 3 passwords to store and protect | One identity for all the services                                                                                                 |
| A key usually allows everything: read, change, delete     | Each identity gets only the **roles** it needs. For example, *Log Analytics Reader* can search logs but never delete them |
| A leaked key works until someone changes it               | Our code uses short **tokens** that stop working after about an hour                                                        |
| Keys are needed on Azure too                              | On Azure, the server uses a **managed identity** with **no password at all**                                          |

That's why our `.env` has **no keys** for Content Safety, AI Search or Azure OpenAI. Entra ID signs our code in to all of them.

---

## Three words you'll see

| Word               | Meaning                                                                                                                                                          |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Identity** | A name that code (or a person) uses to sign in to Azure                                                                                                          |
| **Role**     | A fixed list of things an identity is allowed to do, on one service. For example, *Log Analytics Reader* on the workspace                                      |
| **Token**    | A temporary pass that Entra ID gives to an identity after checking its password. It stops working after about an hour, and our code gets a new one automatically |

---

## The two identities in our project

Our code runs in two places, so we have two identities.

|                               | App registration `incident-logs-loader`                                | Managed identity of the web app                                                         |
| ----------------------------- | ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------- |
| **Where it's used**     | Your laptop                                                              | Azure App Service                                                                       |
| **How it signs in**     | 3 values in `.env`: tenant ID, client ID, client secret                | Azure handles it. **No password anywhere**                                        |
| **When we create it**   | **First**, before every other service                              | **Last**, when we create the web app ([app-service.md](app-service.md))            |
| **What it does**        | Uploads logs, builds the postmortem index, runs the tools while you test | Searches logs and postmortems, and checks text with Prompt Shields. Nothing else        |
| **Can it change data?** | Yes: it uploads logs and postmortems                                     | **No.** Read only. Even if our code had a bug, Azure itself would refuse a change |

---

## How Entra ID connects to the other services

An identity starts with **no permissions at all**. It's only a name and a password. It becomes useful when we give it **roles on each service**.

| Service                                        | Role                          | Given to         | What it allows                                          | Set up in                             |
| ---------------------------------------------- | ----------------------------- | ---------------- | ------------------------------------------------------- | ------------------------------------- |
| **Log Analytics** (data collection rule) | Monitoring Metrics Publisher  | app registration | Upload the logs                                         | Step 4 below                          |
| **Log Analytics** (workspace)            | Log Analytics Reader          | app registration | Search the logs while testing on your laptop            | Step 5 below                          |
| **Log Analytics** (workspace)            | Log Analytics Reader          | managed identity | Search the logs from Azure                              | [app-service.md](app-service.md)       |
| **Content Safety**                       | Cognitive Services User       | both             | Send text to Prompt Shields                             | [content-safety.md](content-safety.md) |
| **AI Search**                            | Search Service Contributor    | app registration | Create the `postmortems` index                        | [ai-search.md](ai-search.md)           |
| **AI Search**                            | Search Index Data Contributor | app registration | Upload the 8 postmortems, and search them while testing | [ai-search.md](ai-search.md)           |
| **AI Search**                            | Search Index Data Reader      | managed identity | Search the postmortems from Azure, and nothing more     | [ai-search.md](ai-search.md)           |

This is why we create the app registration **first**. In each service's setup, there's a step where you search for `incident-logs-loader` and give it a role. It must already exist.

---

## What happens when the code runs

Here is the flow when `send_logs.py` uploads the logs:

```
send_logs.py reads the 3 values from .env
        │
        ▼
It asks Entra ID: "I am incident-logs-loader, here is my password.
                   Give me a token for Log Analytics."
        │
        ▼
Entra ID checks the password → gives back a token (valid for about 1 hour)
        │
        ▼
send_logs.py sends the logs to Log Analytics, with the token
        │
        ▼
Log Analytics asks: "Does incident-logs-loader have a role that allows uploading?"
        │
        ├── yes (Monitoring Metrics Publisher) → the logs are saved
        └── no                                 → "403 Forbidden", nothing is saved
```

Every other part works the same way:

- `build_index.py` asks for a token for **AI Search**.
- The tools ask for tokens for **Log Analytics** and **Content Safety**.

### One line of code does all of this

Every file that talks to Azure uses:

```python
DefaultAzureCredential()
```

It looks for a way to sign in, in this order:

1. If `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` are set (your `.env`), it signs in as the **app registration**.
2. If not, and the code runs on Azure, it signs in as the web app's **managed identity**.

So the same code works on your laptop and on Azure. Only the place it runs changes.

---

## The 3 values in `.env`

| Setting                 | What it is                                                                              |
| ----------------------- | --------------------------------------------------------------------------------------- |
| `AZURE_TENANT_ID`     | Your organisation's ID in Entra ID. The same for every app registration in your account |
| `AZURE_CLIENT_ID`     | The ID of this one app registration. It works like a username                           |
| `AZURE_CLIENT_SECRET` | The app registration's password                                                         |

These 3 are used **only on your laptop**. Never add them to App Service: there, the managed identity signs in instead.

> Portal screens change from time to time. If a button has a slightly different name, look for the closest match.

---

## Step 1 — Create the app registration

1. Go to **https://portal.azure.com** and sign in.
2. In the search bar at the top, type **Microsoft Entra ID**, and click it.
3. On the left menu, under **Manage**, click **App registrations**.
4. At the top, click **+ New registration**.
5. Fill in the form:
   | Field                             | What to enter                                                      | Why                                                       |
   | --------------------------------- | ------------------------------------------------------------------ | --------------------------------------------------------- |
   | **Name**                    | `incident-logs-loader`                                           | Every guide refers to it by this name                     |
   | **Supported account types** | *Accounts in this organizational directory only (Single tenant)* | Only your own organisation can use it                     |
   | **Redirect URI**            | Leave it empty                                                     | It's only for apps where people sign in through a browser |
6. Click **Register**. Azure opens its **Overview** page.

## Step 2 — Copy the tenant ID and the client ID

On the **Overview** page, in the **Essentials** section:

1. Find **Application (client) ID**. Hover over it, click the copy icon, and paste it into `.env`:

   ```
   AZURE_CLIENT_ID=paste-it-here
   ```
2. Find **Directory (tenant) ID** just below. Copy it the same way:

   ```
   AZURE_TENANT_ID=paste-it-here
   ```

Both look like `1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d`. Don't swap them: the **client** ID comes from "Application", and the **tenant** ID comes from "Directory".

## Step 3 — Create its secret (its password)

1. On the left menu of the same app registration, under **Manage**, click **Certificates & secrets**.
2. Make sure the **Client secrets** tab is selected, then click **+ New client secret**.
3. In the form on the right:

   - **Description:** `laptop`
   - **Expires:** keep the default (180 days), or pick 12 months
4. Click **Add**.
5. A new row appears with **Value** and **Secret ID**. Copy the **Value** straight away, and paste it:

   ```
   AZURE_CLIENT_SECRET=paste-it-here
   ```

   - Copy the **Value**, **not** the Secret ID. The Secret ID is only a name for the secret and won't work as a password.
   - Azure shows the Value **only once**. If you leave or refresh the page, it's hidden forever. If that happens, delete that secret and create a new one.

### Check your `.env`

The 3 lines should look like this:

```
AZURE_TENANT_ID=1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d
AZURE_CLIENT_ID=9z8y7x6w-5v4u-3t2s-1r0q-9p8o7n6m5l4k
AZURE_CLIENT_SECRET=Ab1~Cd2Ef3Gh4Ij5Kl6Mn7Op8Qr9St0Uv1Wx2Yz3
```

- No spaces around `=`.
- No quotes.
- Save the file.

**Keep the secret safe:** don't show it on screen while recording, and never commit `.env` to GitHub. The project's `.gitignore` already keeps it out.

**Now go and set up Content Safety and AI Search.** Their guides give `incident-logs-loader` its roles on those services. Come back for Steps 4 and 5 after you've created the Log Analytics workspace and its data collection rule ([log-analytics.md](log-analytics.md)).

---

## Step 4 — Allow it to upload logs

Do this after [log-analytics.md](log-analytics.md) step 3, when the data collection rule exists.

1. In the search bar, type **Data collection rules**, and open `dcr-incident-logs`.
2. On the left menu, click **Access control (IAM)**.
3. Click **+ Add** → **Add role assignment**.
4. Search for the role **Monitoring Metrics Publisher**, select it, and click **Next**.
5. **Assign access to:** *User, group, or service principal*.
6. Click **+ Select members**, search for `incident-logs-loader`, click it, then **Select**.
7. Click **Review + assign**, then **Review + assign** again.

If the `Deployments_CL` table got its own, second rule, do the same on that rule.

## Step 5 — Allow it to search logs (for testing on your laptop)

1. Open your Log Analytics workspace (for example `law-incident-logs`).
2. On the left menu, click **Access control (IAM)** → **+ Add** → **Add role assignment**.
3. Search for the role **Log Analytics Reader**, select it, and click **Next**.
4. **Assign access to:** *User, group, or service principal* → **+ Select members** → `incident-logs-loader` → **Select**.
5. Click **Review + assign**, then **Review + assign** again.

## Wait a few minutes

New roles can take **up to 10 minutes** to start working. If a script says `Forbidden` or `AuthorizationFailed` right after you add a role, wait and try again.

---

## The managed identity (later)

You don't create the managed identity here. It's switched on with one click when you create the web app, at the very end. Then you give it its 3 read-only roles: Log Analytics Reader, Cognitive Services User and Search Index Data Reader. Every click is in [app-service.md](app-service.md).

---

## If something goes wrong

| What you see                                                           | Cause                                                                | Fix                                                                                                      |
| ---------------------------------------------------------------------- | -------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| **New registration** is greyed out, or "insufficient privileges" | Your account isn't allowed to create app registrations               | Ask your Azure admin for the **Application Developer** role, or to create the registration for you |
| You can't see the secret's Value                                       | You left the page after creating it                                  | Delete that secret, then do Step 3 again                                                                 |
| `invalid_client` or `AADSTS7000215`                                | You copied the Secret ID instead of the Value, or the secret expired | Create a new secret and copy its **Value**                                                         |
| `AADSTS700016`                                                       | The client ID or tenant ID is wrong, or the two are swapped          | Copy both again (Step 2)                                                                                 |
| `403 Forbidden` or `AuthorizationFailed`                           | The role is missing, or it was added a few minutes ago               | Check the role on that service's **Access control (IAM)** page, then wait 10 minutes               |
| `incident-logs-loader` doesn't appear in **Select members**    | A typo, or the app registration is in a different directory          | Search again by the exact name; check you're in the same organisation                                    |

---

## In one paragraph

We create an identity in Entra ID so our Python code can prove who it is to Azure, without storing a separate key for each service. On its own, the identity can't do anything. As we set up each service, we give it only the roles it needs: upload logs, build the search index, check text. When the code runs, Entra ID gives it a short-lived token, and each service checks that token against those roles before doing any work. On Azure, the server uses a managed identity instead, with no password at all and read-only roles.
