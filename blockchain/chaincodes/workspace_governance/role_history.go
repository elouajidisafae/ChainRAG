package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"time"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

type RoleChange struct {
	WorkspaceID string `json:"workspace_id"`
	UserID      string `json:"user_id"`
	ActorID     string `json:"actor_id"`
	SignerHash  string `json:"signer_sha256"`
	Previous    string `json:"previous_role"`
	Current     string `json:"new_role"`
	Reason      string `json:"reason"`
	TxID        string `json:"tx_id"`
	RecordedAt  string `json:"recorded_at"`
}

func validRoleReason(reason string) bool {
	switch reason {
	case "ONBOARDING", "RESPONSIBILITY_CHANGE", "ACCESS_REVIEW", "OFFBOARDING", "AUDIT_MANDATE":
		return true
	}
	return false
}

func recordRoleChange(ctx contractapi.TransactionContextInterface, workspaceID, userID, actor, before, after, reason string) error {
	if before == after {
		return nil
	}
	stub := ctx.GetStub()
	ts, err := stub.GetTxTimestamp()
	if err != nil {
		return err
	}
	signer, err := stub.GetCreator()
	if err != nil {
		return err
	}
	digest := sha256.Sum256(signer)
	event := RoleChange{
		WorkspaceID: workspaceID, UserID: userID, ActorID: actor, SignerHash: hex.EncodeToString(digest[:]),
		Previous: before, Current: after, Reason: reason, TxID: stub.GetTxID(),
		RecordedAt: time.Unix(ts.Seconds, int64(ts.Nanos)).UTC().Format(time.RFC3339Nano),
	}
	key, err := stub.CreateCompositeKey("role_history", []string{
		workspaceID, fmt.Sprintf("%020d.%09d", ts.Seconds, ts.Nanos), event.TxID, userID,
	})
	if err != nil {
		return err
	}
	data, err := json.Marshal(event)
	if err != nil {
		return err
	}
	return stub.PutState(key, data)
}

func (s *SmartContract) ListRoleHistory(ctx contractapi.TransactionContextInterface, workspaceID string) ([]RoleChange, error) {
	iter, err := ctx.GetStub().GetStateByPartialCompositeKey("role_history", []string{workspaceID})
	if err != nil {
		return nil, err
	}
	defer iter.Close()
	events := make([]RoleChange, 0)
	for iter.HasNext() {
		item, err := iter.Next()
		if err != nil {
			return nil, err
		}
		var event RoleChange
		if err := json.Unmarshal(item.Value, &event); err != nil {
			return nil, err
		}
		events = append(events, event)
	}
	return events, nil
}

// The application authenticates the actor. The ledger also records the actual proposal signer's digest.
func (s *SmartContract) ChangeWorkspaceRole(ctx contractapi.TransactionContextInterface, workspaceID, actor, userID, operation, role, reason string) error {
	if actor == "" || !validRoleReason(reason) {
		return fmt.Errorf("actor and a recognized role-change reason are required")
	}
	if _, err := s.adminWorkspace(ctx, workspaceID); err != nil {
		return err
	}
	switch operation {
	case "ASSIGN_MEMBER", "REMOVE_MEMBER":
		if err := s.checkManagedMember(ctx, workspaceID, actor, userID); err != nil {
			return err
		}
		if operation == "REMOVE_MEMBER" {
			return s.revokeMember(ctx, workspaceID, userID, actor, reason)
		}
		if role != "End User" && role != "Document Manager" {
			return fmt.Errorf("ordinary membership role required")
		}
		return s.addMember(ctx, workspaceID, userID, role, actor, reason)
	case "REPLACE_MANAGER":
		return s.replaceWorkspaceManager(ctx, workspaceID, userID, actor, reason)
	case "GRANT_AUDITOR", "REMOVE_AUDITOR":
		return s.setWorkspaceAuditor(ctx, workspaceID, userID, actor, reason, operation == "GRANT_AUDITOR")
	}
	return fmt.Errorf("unknown role-change operation")
}

func (s *SmartContract) CreateWorkspaceWithHistory(ctx contractapi.TransactionContextInterface, workspaceID, name, ownerID, actor string) error {
	if actor == "" {
		return fmt.Errorf("administrative actor required")
	}
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return err
	}
	return s.createWorkspace(ctx, workspaceID, name, ownerID, actor)
}
