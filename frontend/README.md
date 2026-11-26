# ChainRAG frontend

The English-language document chat uses the existing ChainRAG backend. It supports workspace selection, workspace-specific conversation history and clickable source references. When PostgreSQL is enabled, sign in to load your private conversations for each workspace. Conversations persist across reloads. In single-user demo mode, conversations stay in the current tab. Each submitted question is evaluated independently. Source excerpts and filenames retain their original language.

## Local development

Start the [ChainRAG backend](../backend/README.md) on port 8002 with Fabric, IPFS, the gateway and Ollama available. Keep the Qdrant configuration used to index the approved documents.

From the repository root, with Node.js 22 or newer:

```bash
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite (port 5173 by default). The development server proxies `/api` to `http://127.0.0.1:8002`. To use another backend during local development, set `CHAINRAG_BACKEND_URL` in `.env.local` before starting Vite.

Use the top navigation to open Chat, Documents, or Review according to your roles. Select a workspace in the sidebar before using a page, even if the list contains only one workspace. The list and roles come from Fabric and reflect the current page's permissions. An account with no eligible workspace sees an empty state. In single-user demo mode, enter a workspace ID manually. For the French document already indexed with demo embeddings, use the same question that worked in Swagger. For a fully English demo using those embeddings, import and approve an English document and ask an English question. The included English suggestions use a leave-policy example.

Build with `npm run build`. The preview server also uses the API proxy. A deployment serving `dist/` needs a same-origin reverse proxy that forwards `/api/*` to the backend and strips the `/api` prefix.

## Upload a document

In signed-in mode, select a workspace where you are a Document Manager and open **Documents**. Select **New upload** above the document list, then choose a PDF, DOCX, TXT or Markdown file up to 10 MiB and select **Upload document**. The backend verifies your role and the file returned by IPFS before registering it in Fabric. A successful upload displays the document ID, scan verdict, version and **Pending review** status. The workspace list shows the status recorded in Fabric. Workspace managers can open **Review** for documents submitted by another user to download a verified original, approve a pending first version or reject it with a reason. Older uploads may require the original filename for approval. See the [backend guide](../backend/README.md#document-list-and-first-version-review) for the Fabric upgrade.

Select **Versions** next to a document to inspect its current and historical versions. Expand **Ledger details** to see the recorded proofs. Review permissions and the upload workflow still apply separately.

### Upload and activate a later version

Sign in as a **Document Manager**, open **Documents**, choose a workspace and open **Versions** on an approved document. Select **New version**, choose the revised file, and select **Upload version**. The old version remains **Active in chat** while the new one is **Pending review**.

Sign in as a different **Workspace Manager**, open **Review**, choose the same workspace, and open the pending version. Use **Download verified file** to inspect the submitted revision and select **Approve and activate**. The backend verifies IPFS and the indexed chunks before Fabric switches the active version. Open **Versions** again to see the new version **Active in chat** and the previous version **Superseded**. To reject a pending revision, enter a reason and select **Reject version**. The active version remains available to the chat, and a corrected upload receives the next unused version number.

As a Workspace Manager, open **Documents → Versions**, select **Revoke active version**, enter a reason, then confirm. The version history and document list refresh to show **Revoked**. For a chat test, confirm the revoked document's ID is absent from the sources. A workspace that has other matching approved documents can still return an answer.

## Workspace administration

System administrators see **Administration** in the top navigation. They can create a workspace and assign an existing account as its manager. Follow the [backend setup](../backend/README.md#workspace-administration) to provision the role and deploy the workspace directory query.

In **Administration → Users**, a system administrator can create, disable, and re-enable ordinary accounts. Workspace role assignment remains separate from account creation.

A Workspace Manager can open **Members**, select a managed workspace, and assign or remove a membership. Open the same workspace as the invited account after refreshing or signing in again. See [workspace membership setup](../backend/README.md#workspace-membership) for the Fabric upgrade.

**Administration → Maintenance** shows the latest read-only service checks and can refresh them on demand.
