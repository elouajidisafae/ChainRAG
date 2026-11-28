# Workspace roles and report alerts

## Upgrade an existing WSL installation

Start the existing peers and orderer. From the repository root, look up the committed sequence of **workspace_governance** before deploying. Each chaincode has its own sequence.

```bash
cd ~/chainrag/fabric/fabric-samples/test-network
export PATH="$PWD/../bin:$PATH"
export FABRIC_CFG_PATH="$PWD/../config"
source scripts/envVar.sh
setGlobals 1

peer lifecycle chaincode querycommitted -C chainrag-channel -n workspace_governance
```

Use the next sequence and a new version label. For example, if the committed sequence is 1:

```bash
./network.sh deployCC -ccn workspace_governance \
  -ccp ../../../blockchain/chaincodes/workspace_governance -ccl go \
  -c chainrag-channel -ccv 2.0 -ccs 2
```

Restart the gateway on port 8001 and the application backend on port 8002 with their existing settings. The backend updates the report table on startup. Refresh the frontend.

## Assign roles and review reports

- **Administration → Workspaces → Manage access** lets a system administrator grant or remove audit access and replace the workspace manager. Replacement removes the previous manager's workspace access. On a workspace enforcing certified reviews, provision the new manager's certificate before replacing the previous manager. The administrative Fabric transactions use the gateway's Org1 administrator identity.
- **Members** lists the ordinary team roles. A workspace manager can assign or change **End User** and **Document Manager** roles and remove those memberships.
- **Review → Answer reports** lets a workspace manager mark reports **Under review** and then **Resolved**, with an internal note. This page shows the reason, query ID and cited source references.
- Three distinct reports that cite the same document version in a rolling seven-day window trigger one in-app alert while at least one of those reports remains unresolved. The manager can open the list filtered to that version. If an unresolved report in the group is older than 48 hours, the alert appears in **Administration → Workspaces** with workspace-level information. The thresholds are fixed for this demo.

Answer reports and alerts use PostgreSQL. The manager's report list excludes the question, the answer and the private conversation.
