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

## Role history and correction cases

Upgrade both `workspace_governance` and `audit_registry` on the existing channel. Run `querycommitted` for each chaincode separately and deploy each at its own next sequence using the corresponding source directory. Keep the existing channel and volumes. Restart the gateway and backend afterward. PostgreSQL creates the case tables automatically.

In **Members** or **Manage access**, select a role-change reason. **Role history** displays the previous and new role, application actor, signer fingerprint, timestamp and Fabric transaction. The workspace creation and role mutation transactions write their history entries atomically with the role change. The entries start at the upgrade. The application authenticates the actor and the gateway submits the Fabric transaction with its Org1 admin identity.

1. In **Review → Answer reports**, open a report and select **Take ownership**.
2. Select a cited version, choose an active **Document Manager**, add a note and select **Request a correction**.
3. The Document Manager opens **Documents → Correction requests**. Submit a newer version from the document's **Versions** window, then link the submitted version in the correction case.
4. Approve that version through the existing **Review** queue. An authorized **End User** asks a verification question and shares its Query ID. An **Auditor** anchors that query journal in Fabric. It must cite the corrected version and include the matching verification of the active Fabric record.
5. The case owner enters the anchored verification Query ID and a closure note, then selects **Close as source updated**. **Close as source revoked** is available when Fabric confirms the cited version was revoked.
6. If Fabric is temporarily unavailable, **Retry Fabric anchor** uses the original recorded events. The case remains pending until Fabric confirms its closure. The auditor can enter the reported Query ID in **Audit → Verify correction case** to compare the event log with Fabric.

The case events are stored in PostgreSQL. Fabric stores the hash of each event and the case and event identifiers. The audit verification screen exposes event types, verification results and transaction IDs. The question, answer and internal case notes stay off-chain.

## Global audit access

Upgrade `workspace_governance` to its next committed sequence, then restart the gateway and backend. In **Administration → Audit access**, choose **Assign auditor**. Use a dedicated existing account or create one in the dialog. A global mandate applies to all active workspaces, including future workspaces. The audit interface and Fabric anchoring use the same effective access.

Existing workspace-specific auditors retain their original scope until assigned a global mandate. When a global mandate is granted, it takes precedence over earlier audit assignments. Revoking that mandate removes audit access, including those earlier assignments. The decision, actor and transaction are visible under **Audit access history → Transaction details**.
