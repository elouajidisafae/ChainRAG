package main

import (
	"encoding/json"
	"fmt"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

func requireWorkspaceAdmin(ctx contractapi.TransactionContextInterface) error {
	identity := ctx.GetClientIdentity()
	msp, err := identity.GetMSPID()
	if err != nil || msp != "Org1MSP" {
		return fmt.Errorf("Org1 administrator required")
	}
	cert, err := identity.GetX509Certificate()
	if err != nil || cert == nil {
		return fmt.Errorf("administrator certificate required")
	}
	for _, unit := range cert.Subject.OrganizationalUnit {
		if unit == "admin" {
			return nil
		}
	}
	return fmt.Errorf("administrator certificate required")
}

func (s *SmartContract) adminWorkspace(ctx contractapi.TransactionContextInterface, workspaceID string) (*Workspace, error) {
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return nil, err
	}
	workspace, err := s.GetWorkspace(ctx, workspaceID)
	if err != nil {
		return nil, err
	}
	if !workspace.IsActive {
		return nil, fmt.Errorf("active workspace required")
	}
	return workspace, nil
}

func (s *SmartContract) ReplaceWorkspaceManager(ctx contractapi.TransactionContextInterface, workspaceID, userID string) error {
	return s.replaceWorkspaceManager(ctx, workspaceID, userID, "", "LEGACY")
}

func (s *SmartContract) replaceWorkspaceManager(ctx contractapi.TransactionContextInterface, workspaceID, userID, actor, reason string) error {
	workspace, err := s.adminWorkspace(ctx, workspaceID)
	if err != nil {
		return err
	}
	if workspace.OwnerID == userID || userID == "" {
		return fmt.Errorf("choose a different account")
	}
	member, err := s.readMember(ctx, workspaceID, userID)
	if err != nil {
		return err
	}
	if member != nil && member.Status == "ACTIVE" && member.Role != "Workspace Manager" {
		return fmt.Errorf("the account already has a different workspace role")
	}
	if err := s.revokeMember(ctx, workspaceID, workspace.OwnerID, actor, reason); err != nil {
		return err
	}
	if err := s.addMember(ctx, workspaceID, userID, "Workspace Manager", actor, reason); err != nil {
		return err
	}
	workspace.OwnerID = userID
	data, err := json.Marshal(workspace)
	if err != nil {
		return err
	}
	return ctx.GetStub().PutState("WORKSPACE_"+workspaceID, data)
}

func (s *SmartContract) SetWorkspaceAuditor(ctx contractapi.TransactionContextInterface, workspaceID, userID string, active bool) error {
	return s.setWorkspaceAuditor(ctx, workspaceID, userID, "", "LEGACY", active)
}

func (s *SmartContract) setWorkspaceAuditor(ctx contractapi.TransactionContextInterface, workspaceID, userID, actor, reason string, active bool) error {
	workspace, err := s.adminWorkspace(ctx, workspaceID)
	if err != nil {
		return err
	}
	if workspace.OwnerID == userID || userID == "" {
		return fmt.Errorf("choose an account other than the workspace manager")
	}
	member, err := s.readMember(ctx, workspaceID, userID)
	if err != nil {
		return err
	}
	if active {
		if member != nil && member.Status == "ACTIVE" {
			if member.Role == "Auditor" {
				return nil
			}
			return fmt.Errorf("the account already has a different workspace role")
		}
		return s.addMember(ctx, workspaceID, userID, "Auditor", actor, reason)
	}
	if member == nil || member.Role != "Auditor" {
		return fmt.Errorf("auditor membership required")
	}
	return s.revokeMember(ctx, workspaceID, userID, actor, reason)
}
