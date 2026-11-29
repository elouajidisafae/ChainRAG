package main

import (
	"encoding/json"
	"fmt"
	"time"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

const globalAuditScope = "__GLOBAL_AUDIT__"

func (s *SmartContract) globalAuditor(ctx contractapi.TransactionContextInterface, userID string) (*MemberRole, error) {
	data, err := ctx.GetStub().GetState("GLOBAL_AUDITOR_" + userID)
	if err != nil || data == nil {
		return nil, err
	}
	var member MemberRole
	if err := json.Unmarshal(data, &member); err != nil {
		return nil, err
	}
	return &member, nil
}

func (s *SmartContract) SetGlobalAuditor(ctx contractapi.TransactionContextInterface, actor, userID, reason string, active bool) error {
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return err
	}
	if actor == "" || userID == "" || !validRoleReason(reason) {
		return fmt.Errorf("actor, account and recognized reason required")
	}
	previous, err := s.globalAuditor(ctx, userID)
	if err != nil {
		return err
	}
	wasActive := previous != nil && previous.Status == "ACTIVE"
	if active == wasActive {
		return nil
	}
	var member MemberRole
	before, after := "Auditor", ""
	if active {
		workspaces, err := s.ListWorkspaces(ctx)
		if err != nil {
			return err
		}
		for _, workspace := range workspaces {
			member, err := s.readMember(ctx, workspace.WorkspaceID, userID)
			if err != nil {
				return err
			}
			if member != nil && member.Status == "ACTIVE" && member.Role != "Auditor" {
				return fmt.Errorf("global auditors require a dedicated audit account")
			}
		}
		before, after = "", "Auditor"
		stamp, err := ctx.GetStub().GetTxTimestamp()
		if err != nil {
			return err
		}
		member = MemberRole{WorkspaceID: globalAuditScope, UserID: userID, Role: "Auditor",
			Status: "ACTIVE", AssignedAt: time.Unix(stamp.Seconds, int64(stamp.Nanos)).UTC().Format(time.RFC3339Nano)}
	} else {
		member = *previous
		member.Status = "REVOKED"
	}
	data, err := json.Marshal(member)
	if err != nil {
		return err
	}
	if err := recordRoleChange(ctx, globalAuditScope, userID, actor, before, after, reason); err != nil {
		return err
	}
	return ctx.GetStub().PutState("GLOBAL_AUDITOR_"+userID, data)
}

func (s *SmartContract) ListGlobalAuditors(ctx contractapi.TransactionContextInterface) ([]MemberRole, error) {
	iter, err := ctx.GetStub().GetStateByRange("GLOBAL_AUDITOR_", "GLOBAL_AUDITOR`")
	if err != nil {
		return nil, err
	}
	defer iter.Close()
	members := make([]MemberRole, 0)
	for iter.HasNext() {
		item, err := iter.Next()
		if err != nil {
			return nil, err
		}
		var member MemberRole
		if err := json.Unmarshal(item.Value, &member); err != nil {
			return nil, err
		}
		members = append(members, member)
	}
	return members, nil
}

func (s *SmartContract) effectiveGlobalAuditor(ctx contractapi.TransactionContextInterface, workspaceID, userID string) (*MemberRole, error) {
	member, err := s.globalAuditor(ctx, userID)
	if err != nil || member == nil || member.Status != "ACTIVE" {
		return nil, err
	}
	workspace, err := s.GetWorkspace(ctx, workspaceID)
	if err != nil || !workspace.IsActive {
		return nil, err
	}
	member.WorkspaceID = workspaceID
	return member, nil
}
