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

After sign-in, select a workspace by name in the sidebar. The list and your role come from Fabric. In single-user demo mode, you can enter a workspace ID manually; the default is `WS_IMPORT_DEMO`. For the French document already indexed with demo embeddings, use the same question that worked in Swagger. For a fully English demo using those embeddings, import and approve an English document and ask an English question. The included English suggestions use a leave-policy example.

Build with `npm run build`. The preview server also uses the API proxy. A deployment serving `dist/` needs a same-origin reverse proxy that forwards `/api/*` to the backend and strips the `/api` prefix.
